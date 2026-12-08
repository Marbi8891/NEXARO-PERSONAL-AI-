"""Módulo Developer: claves de API de una organización, su uso y el endpoint público /api/v1."""

import asyncio
import contextlib
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.usage import UsageStore
from nexaro_api.assist import ai_http_error
from nexaro_api.deps import (
    ChatKey,
    Ctx,
    OrgAccess,
    ReadKey,
    acquire_generation,
    client_ip,
    require_permission,
    validate_origin,
)
from nexaro_api.routers.chat import _sentinel_check, resolve_agent
from nexaro_api.schemas import ApiKeyCreateRequest, ServiceChatRequest
from nexaro_core.api_keys import (
    ApiKeyError,
    ApiKeyIdentity,
    KeyLimitError,
    create_api_key,
    list_api_keys,
)
from nexaro_core.api_keys import revoke_api_key as revoke
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from nexaro_core.integrations import PLD, PROMPT_BLOCKED, is_pld_enabled
from nexaro_core.observability import request_id_var
from products.personal_ai.service import ConversationNotFoundError

router = APIRouter(tags=["developer"])

CanManageKeys = Annotated[OrgAccess, Depends(require_permission("api_keys:manage"))]
CanReadUsage = Annotated[OrgAccess, Depends(require_permission("usage:read"))]
MAX_DAYS = 90


@router.get("/api/organizations/{organization_id}/api-keys")
def keys(organization_id: str, access: CanManageKeys, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"api_keys": list_api_keys(db, organization_id)}


@router.post("/api/organizations/{organization_id}/api-keys", status_code=201)
def create(
    organization_id: str,
    body: ApiKeyCreateRequest,
    request: Request,
    access: CanManageKeys,
    ctx: Ctx,
) -> dict[str, Any]:
    """La respuesta incluye `secret`, la única vez que se muestra la clave completa."""
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        begin_write(db)
        try:
            created = create_api_key(
                db,
                organization_id,
                body.name.strip(),
                access.user["id"],
                body.expires_in_days,
                body.scopes,
                body.integration,
            )
        except KeyLimitError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ApiKeyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        record_event(
            db,
            "apikey.create",
            "success",
            actor_user_id=access.user["id"],
            target_type="api_key",
            target_id=created["id"],
            ip=client_ip(request),
            details={
                "organization": organization_id,
                "name": created["name"],
                "scopes": created["scopes"],
                "integration": created["integration"],
            },
        )
    return created


@router.delete("/api/organizations/{organization_id}/api-keys/{key_id}", status_code=204)
def revoke_api_key(
    organization_id: str, key_id: str, request: Request, access: CanManageKeys, ctx: Ctx
) -> None:
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        begin_write(db)
        if not revoke(db, organization_id, key_id):
            raise HTTPException(status_code=404, detail="Clave no encontrada")
        record_event(
            db,
            "apikey.revoke",
            "success",
            actor_user_id=access.user["id"],
            target_type="api_key",
            target_id=key_id,
            ip=client_ip(request),
            details={"organization": organization_id},
        )


@router.get("/api/organizations/{organization_id}/usage")
def usage(organization_id: str, access: CanReadUsage, ctx: Ctx, days: int = 30) -> dict[str, Any]:
    """Uso de la organización por clave de API (solo lo que pasó por una clave)."""
    days = min(max(days, 1), MAX_DAYS)
    rows = UsageStore(ctx.database).by_api_key(organization_id, days)
    return {"days": days, "keys": rows}


@router.post("/api/v1/chat")
async def public_chat(body: ServiceChatRequest, key: ChatKey, ctx: Ctx) -> dict[str, Any]:
    """Chat de servicio (ADR-0029, ADR-0054). Respuesta uniforme sea cual sea el modelo:
    `request_id`, `agent`, `model`, `routing`, `latency_ms` y `usage` además de la respuesta.
    Con `store=false` no queda nada de la conversación en NEXARO."""
    if body.file_ids:  # los archivos son de un usuario, no de la organización de la clave
        raise HTTPException(status_code=422, detail="Los adjuntos solo se admiten en el chat web")
    if key.integration == PLD and not await asyncio.to_thread(_pld_enabled, ctx):
        # Interruptor del administrador (ADR-0055): PLD lo trata como «Milo no disponible»
        raise HTTPException(status_code=503, detail=PLD_DISABLED)
    # El mismo filtro que el chat web: una clave de servicio no es una vía para saltárselo.
    try:
        await asyncio.to_thread(_sentinel_check, body.message)
    except HTTPException:
        await asyncio.to_thread(_record_blocked, ctx, key)
        raise
    # Ya hay límite por minuto y clave (key_limiter); aquí solo el tope de generaciones.
    profile = resolve_agent(ctx, key.user_id, body.agent_id)
    lease = acquire_generation(ctx, f"key:{key.key_id}", rate_limit=False)
    started = time.perf_counter()
    outcome = None
    try:
        outcome = await ctx.personal_ai.chat(
            key.user_id,
            body.message,
            body.conversation_id,
            organization_id=key.organization_id,
            api_key_id=key.key_id,
            agent=profile.base_agent,
            model=body.model,
            profile=profile,
            temperature=body.temperature,
        )
    except ConversationNotFoundError:
        raise HTTPException(status_code=404, detail="Conversación no encontrada") from None
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise ai_http_error(exc, structured=False) from exc
    finally:
        lease.release()
        if not body.store and outcome is not None:
            await asyncio.to_thread(_forget, ctx, key.user_id, outcome.conversation_id)
    return {
        "request_id": request_id_var.get(),
        "conversation_id": outcome.conversation_id if body.store else None,
        "answer": outcome.answer,
        "agent": body.agent_id,
        "model": outcome.model,
        "routing": outcome.routing,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "usage": {"input_tokens": outcome.input_tokens, "output_tokens": outcome.output_tokens},
    }


PLD_DISABLED = "La integración con Python Learning Dashboard está desactivada"


def _pld_enabled(ctx: Ctx) -> bool:
    with ctx.database.connect() as db:
        return is_pld_enabled(db)


def _record_blocked(ctx: Ctx, key: ApiKeyIdentity) -> None:
    """Bloqueo de SENTINEL por una clave: cuenta para el panel de la integración. Sin el texto."""
    with ctx.database.connect() as db:
        begin_write(db)
        record_event(
            db,
            PROMPT_BLOCKED,
            "denied",
            target_type="api_key",
            target_id=key.key_id,
            details={"organization": key.organization_id, "integration": key.integration},
        )


def _forget(ctx: Ctx, user_id: str, conversation_id: str) -> None:
    """Borra la conversación efímera (preguntas y respuestas). Si un fallo ya la deshizo, no
    queda nada que borrar."""
    with contextlib.suppress(ConversationNotFoundError):
        ctx.personal_ai.delete_conversation(user_id, conversation_id)


@router.get("/api/v1/conversations")
def public_conversations(key: ReadKey, ctx: Ctx, limit: int = 50) -> dict[str, Any]:
    """Conversaciones creadas con claves de la organización de esta clave (no el chat web)."""
    limit = min(max(limit, 1), 100)
    rows = ctx.personal_ai.list_conversations(
        key.user_id, limit=limit, organization_id=key.organization_id
    )
    return {"conversations": rows}


@router.get("/api/v1/conversations/{conversation_id}")
def public_conversation(conversation_id: str, key: ReadKey, ctx: Ctx) -> dict[str, Any]:
    try:
        return ctx.personal_ai.get_conversation(
            key.user_id, conversation_id, organization_id=key.organization_id
        )
    except ConversationNotFoundError:
        raise HTTPException(status_code=404, detail="Conversación no encontrada") from None
