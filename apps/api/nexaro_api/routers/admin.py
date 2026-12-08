import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from ai_gateway.errors import ModelNotAvailableError, PolicyError, ProviderError
from ai_gateway.usage import UsageStore
from nexaro_api import model_registry, system_status
from nexaro_api.deps import AdminUser, Ctx, client_ip, validate_origin
from nexaro_api.schemas import (
    MODEL_NAME,
    AdminCreateUserRequest,
    IntegrationSettingRequest,
    ModelPullRequest,
    RegistrationSettingRequest,
    UserActiveRequest,
)
from nexaro_core.audit import list_events, record_event, security_summary
from nexaro_core.database import begin_write
from nexaro_core.identity import (
    LastAdminError,
    approve_user,
    create_user,
    ensure_not_last_admin,
    get_registration_enabled,
    list_users,
    reject_user,
    revoke_user_sessions,
    set_registration_enabled,
    set_user_active,
)
from nexaro_core.integrations import pld_overview, set_pld_enabled

router = APIRouter(prefix="/api/admin", tags=["admin"])

# Una sola descarga de modelo a la vez por proceso: ocupa la red, el disco y a Ollama.
_PULL_LOCK = asyncio.Lock()


@router.get("/users")
def admin_list_users(admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {
            "users": list_users(db),
            "public_registration_enabled": get_registration_enabled(db),
        }


@router.post("/users", status_code=201)
def admin_create_user(
    request: Request, credentials: AdminCreateUserRequest, admin: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)

    with ctx.database.connect() as db:
        try:
            user_id = create_user(db, credentials.email, credentials.password, approved=True)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409, detail="Ya existe una cuenta con ese correo"
            ) from exc
        record_event(
            db,
            "admin.user_create",
            "success",
            actor_user_id=admin["id"],
            target_type="user",
            target_id=user_id,
            ip=client_ip(request),
        )

    return {
        "created": True,
        "user_id": user_id,
        "role": "user",
        "approval_status": "approved",
        "is_active": True,
    }


@router.post("/users/{user_id}/approve")
def admin_approve_user(
    user_id: str, request: Request, admin: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)

    with ctx.database.connect() as db:
        if not approve_user(db, user_id):
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        record_event(
            db,
            "admin.user_approve",
            "success",
            actor_user_id=admin["id"],
            target_type="user",
            target_id=user_id,
            ip=client_ip(request),
        )

    return {"updated": True, "approval_status": "approved", "is_active": True}


@router.post("/users/{user_id}/reject")
def admin_reject_user(user_id: str, request: Request, admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)

    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="No puedes rechazar tu propia cuenta")

    with ctx.database.connect() as db:
        begin_write(db)
        try:
            ensure_not_last_admin(db, user_id)
        except LastAdminError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not reject_user(db, user_id):
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        revoked = revoke_user_sessions(db, user_id)
        record_event(
            db,
            "admin.user_reject",
            "success",
            actor_user_id=admin["id"],
            target_type="user",
            target_id=user_id,
            ip=client_ip(request),
            details={"sessions_revoked": revoked},
        )

    return {"updated": True, "approval_status": "rejected", "is_active": False}


@router.patch("/users/{user_id}/active")
def admin_set_user_active(
    user_id: str, request: Request, payload: UserActiveRequest, admin: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)

    if user_id == admin["id"] and not payload.active:
        raise HTTPException(status_code=400, detail="No puedes desactivar tu propia cuenta")

    with ctx.database.connect() as db:
        begin_write(db)
        if not payload.active:
            try:
                ensure_not_last_admin(db, user_id)
            except LastAdminError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not set_user_active(db, user_id, payload.active):
            raise HTTPException(status_code=404, detail="Usuario no encontrado")
        revoked = 0 if payload.active else revoke_user_sessions(db, user_id)
        record_event(
            db,
            "admin.user_activate" if payload.active else "admin.user_deactivate",
            "success",
            actor_user_id=admin["id"],
            target_type="user",
            target_id=user_id,
            ip=client_ip(request),
            details={"sessions_revoked": revoked},
        )

    return {"updated": True, "is_active": payload.active}


@router.patch("/settings/registration")
def admin_set_registration(
    request: Request, payload: RegistrationSettingRequest, admin: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)

    with ctx.database.connect() as db:
        set_registration_enabled(db, payload.enabled)
        record_event(
            db,
            "admin.registration_toggle",
            "success",
            actor_user_id=admin["id"],
            ip=client_ip(request),
            details={"enabled": payload.enabled},
        )

    return {"updated": True, "public_registration_enabled": payload.enabled}


@router.get("/integrations/pld")
def admin_pld_integration(
    admin: AdminUser, ctx: Ctx, days: Annotated[int, Query(ge=1, le=90)] = 7
) -> dict[str, Any]:
    """Integración con Python Learning Dashboard (ADR-0055): interruptor, claves, estado de la
    conexión y métricas agregadas (peticiones, modelos, latencia, tokens, fallos, bloqueos de
    SENTINEL). Sin texto de conversaciones: no se guarda."""
    with ctx.database.connect() as db:
        return pld_overview(db, days)


@router.patch("/integrations/pld")
def admin_set_pld_integration(
    request: Request, payload: IntegrationSettingRequest, admin: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        begin_write(db)
        set_pld_enabled(db, payload.enabled)
        record_event(
            db,
            "admin.integration_toggle",
            "success",
            actor_user_id=admin["id"],
            ip=client_ip(request),
            details={"integration": "pld", "enabled": payload.enabled},
        )
    return {"updated": True, "enabled": payload.enabled}


@router.get("/audit")
def admin_audit(
    admin: AdminUser, ctx: Ctx, limit: int = 100, action: str | None = None
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"events": list_events(db, limit=limit, action=action)}


@router.get("/security")
def admin_security(admin: AdminUser, ctx: Ctx, days: int = 14) -> dict[str, Any]:
    """Resumen de seguridad derivado de la auditoría (solo administradores de plataforma)."""
    days = min(max(days, 1), 90)
    with ctx.database.connect() as db:
        return {"days": days, **security_summary(db, days=days)}


@router.get("/models")
async def admin_models(admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    """Rutas del gateway: modelo configurado, si está instalado, salud y cortacircuitos."""
    describe = getattr(ctx.provider, "describe", None)
    return {"routes": await describe() if describe is not None else []}


@router.get("/models/registry")
async def admin_model_registry(admin: AdminUser, ctx: Ctx, days: int = 7) -> dict[str, Any]:
    """Registro de modelos (APEX A3): instalados, configurados y usados, con lo que el proveedor
    declara (contexto, capacidades) y lo medido en `days` días (peticiones, errores, latencia)."""
    return await model_registry.collect(ctx, min(max(days, 1), 90))


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _audit_model(
    ctx: Ctx, request: Request, admin: dict[str, Any], action: str, outcome: str, model: str
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            outcome,  # type: ignore[arg-type]
            actor_user_id=admin["id"],
            target_type="model",
            target_id=model,
            ip=client_ip(request),
        )


@router.post("/models/pull")
async def admin_pull_model(
    request: Request, body: ModelPullRequest, admin: AdminUser, ctx: Ctx
) -> StreamingResponse:
    """Descarga un modelo en Ollama (solo administradores). SSE: start, progress*, done | error.
    Una sola descarga a la vez; si ya hay una, el primer evento es `error`. Cerrar la petición
    corta la conexión con Ollama."""
    validate_origin(request, ctx)
    pull = getattr(ctx.provider, "pull_model", None)
    if pull is None:
        raise HTTPException(
            status_code=422, detail="El proveedor configurado no permite instalar modelos"
        )

    async def events() -> AsyncIterator[str]:
        if _PULL_LOCK.locked():
            yield _sse(
                {"event": "error", "message": "Ya hay una descarga en curso. Espera a que termine."}
            )
            return
        async with _PULL_LOCK:
            yield _sse({"event": "start", "model": body.model})
            outcome = "failure"
            try:
                async for item in pull(body.model):
                    yield _sse({"event": "progress", **item})
                outcome = "success"
                yield _sse({"event": "done", "model": body.model})
            except ModelNotAvailableError as exc:
                yield _sse({"event": "error", "message": str(exc)})
            except ProviderError:
                # El detalle del proveedor (URLs internas) no se devuelve al cliente.
                yield _sse({"event": "error", "message": "Ollama no ha podido descargar el modelo"})
            finally:
                _audit_model(ctx, request, admin, "admin.model_pull", outcome, body.model)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.delete("/models")
async def admin_delete_model(
    request: Request,
    admin: AdminUser,
    ctx: Ctx,
    name: Annotated[str, Query(min_length=1, max_length=200, pattern=MODEL_NAME)],
) -> dict[str, Any]:
    """Desinstala un modelo de Ollama. No se puede borrar uno de las rutas configuradas."""
    validate_origin(request, ctx)
    delete = getattr(ctx.provider, "delete_model", None)
    if delete is None:
        raise HTTPException(
            status_code=422, detail="El proveedor configurado no permite desinstalar modelos"
        )
    try:
        deleted = await delete(name)
    except ModelNotAvailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except PolicyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail="Ollama no ha podido borrar el modelo") from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Ese modelo no está instalado")
    _audit_model(ctx, request, admin, "admin.model_delete", "success", name)
    return {"deleted": True, "model": name}


@router.get("/usage")
def admin_usage(admin: AdminUser, ctx: Ctx, days: int = 30) -> dict[str, Any]:
    store = UsageStore(ctx.database)
    return {
        "usage": store.summary(min(max(days, 1), 365)),
        "inference": store.inference(min(max(days, 1), 365)),
        "by_experience": store.by_experience(min(max(days, 1), 365)),  # ADR-0029 (aditivo)
        "month_cost_usd": store.month_cost_usd(),
    }


@router.get("/status")
async def admin_status(admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    """Panel de operaciones: backend, Ollama, base de datos, recursos, peticiones y copias."""
    return await system_status.collect(ctx, ctx.metrics)
