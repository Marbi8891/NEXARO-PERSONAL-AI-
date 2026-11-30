"""Career Assistant, fase 1 (ADR-0037): perfil profesional, ofertas, requisitos y encaje.

Todo es del usuario de la sesión: lo ajeno responde 404, igual que lo inexistente. La IA solo
PROPONE (datos de la oferta, requisitos y veredictos); nada se guarda sin que el usuario lo
confirme. La puntuación la calcula el código (products/career/matching.py).

Privacidad: la auditoría registra acciones e ids, nunca el contenido del perfil ni de la oferta.
Si la plataforma permite proveedores en la nube, cada llamada al modelo exige `allow_cloud`.
"""

import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from ai_gateway.router import Task
from nexaro_api.assist import complete_once, experience_profile
from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import (
    CareerApplicationCreateRequest,
    CareerApplicationUpdateRequest,
    CareerAssistRequest,
    CareerFromUrlRequest,
    CareerImportRequest,
    CareerItemRequest,
    CareerItemUpdateRequest,
    CareerMatchRequest,
    CareerMatchSuggestRequest,
    CareerProfileRequest,
    CareerRequirementsRequest,
)
from nexaro_core.audit import record_event
from nexaro_core.config import CLOUD_PROVIDERS
from nexaro_core.database import begin_write
from products.career import applications as apps
from products.career import assist, fetch
from products.career import profile as prof
from products.career.applications import DuplicateOfferError
from products.career.profile import CareerNotFoundError, CareerValidationError
from products.writing import documents as writing
from products.writing.documents import WritingNotFoundError, WritingValidationError

router = APIRouter(prefix="/api/career", tags=["career"])

logger = logging.getLogger(__name__)

NOT_FOUND = HTTPException(status_code=404, detail="Candidatura no encontrada")
ITEM_NOT_FOUND = HTTPException(status_code=404, detail="Elemento no encontrado")
AGENT = "productivity"
TASK: Task = "reasoning"
DEFAULT_TEMPERATURE = 0.1  # extracción y veredictos: se busca estabilidad, no creatividad


def _audit(
    ctx: Ctx, request: Request, user: dict[str, Any], action: str, target_type: str, target: str
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type=target_type,
            target_id=target,
            ip=client_ip(request),
        )


def _invalid(error: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(error))


def _cloud_guard(ctx: Ctx, allow_cloud: bool) -> None:
    """Perfil y ofertas son datos personales: solo salen a la nube con confirmación expresa."""
    settings = ctx.settings
    cloud = settings.ai_allow_cloud and bool(set(settings.ai_provider_order) & CLOUD_PROVIDERS)
    if cloud and not allow_cloud:
        raise HTTPException(
            status_code=409,
            detail=(
                "Hay proveedores en la nube configurados: confirma que el texto puede salir"
                " del equipo"
            ),
        )


# ---------------------------------------------------------------------------- perfil


@router.get("/profile")
def get_profile(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return prof.get_profile(db, user["id"])


@router.put("/profile")
def save_profile(
    body: CareerProfileRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return prof.save_profile(db, user["id"], body.model_dump(exclude_unset=True))
    except CareerValidationError as error:
        raise _invalid(error) from None


@router.post("/profile/items", status_code=201)
def create_item(
    body: CareerItemRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return prof.create_item(db, user["id"], body.model_dump())
    except CareerValidationError as error:
        raise _invalid(error) from None


@router.patch("/profile/items/{item_id}")
def update_item(
    item_id: int, body: CareerItemUpdateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return prof.update_item(db, user["id"], item_id, body.model_dump(exclude_unset=True))
    except CareerNotFoundError:
        raise ITEM_NOT_FOUND from None
    except CareerValidationError as error:
        raise _invalid(error) from None


@router.delete("/profile/items/{item_id}", status_code=204)
def delete_item(item_id: int, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    """Los análisis ya guardados conservan el id citado aunque el elemento ya no exista."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            prof.delete_item(db, user["id"], item_id)
    except CareerNotFoundError:
        raise ITEM_NOT_FOUND from None
    return Response(status_code=204)


@router.post("/profile/import")
def import_profile(
    body: CareerImportRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Carga un perfil (JSON) sin duplicar elementos. Todo o nada."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            result = prof.import_profile(db, user["id"], body.model_dump())
    except CareerValidationError as error:
        raise _invalid(error) from None
    _audit(ctx, request, user, "career.import", "career_profile", user["id"])
    return result


@router.post("/profile/document")
def context_document(request: Request, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    """Escribe en Writing el contexto profesional generado con el perfil (sin IA). Si ya existe,
    lo actualiza: Writing guarda la versión anterior."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            data = prof.get_profile(db, user["id"])
            profile = data["profile"]
            content = prof.context_markdown(profile, data["items"], date.today().isoformat())
            title = f"Contexto profesional — {profile['full_name'] or 'mi perfil'}"[:200]
            document = None
            if profile["context_document_id"]:
                try:
                    document = writing.update_document(
                        db,
                        user["id"],
                        profile["context_document_id"],
                        {"title": title, "content": content},
                    )
                except WritingNotFoundError:
                    document = None
            created = document is None
            if document is None:
                document = writing.create_document(
                    db, user["id"], {"title": title, "kind": "document", "content": content}
                )
                prof.set_context_document(db, user["id"], document["id"])
    except WritingValidationError as error:
        raise _invalid(error) from None
    _audit(ctx, request, user, "career.context_document", "career_profile", user["id"])
    return {"document_id": document["id"], "created": created, "version": document["version"]}


@router.get("/export")
def export_all(request: Request, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        data = prof.export_all(db, user["id"])
    _audit(ctx, request, user, "career.export", "career_profile", user["id"])
    return data


@router.delete("/profile", status_code=204)
def delete_all(request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    """Borra perfil, elementos, ofertas, candidaturas y análisis del usuario."""
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        begin_write(db)
        prof.delete_all(db, user["id"])
    _audit(ctx, request, user, "career.delete_all", "career_profile", user["id"])
    return Response(status_code=204)


# ---------------------------------------------------------------------------- candidaturas


@router.get("/applications")
def list_applications(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"applications": apps.list_applications(db, user["id"])}


@router.post("/applications", status_code=201)
def create_application(
    body: CareerApplicationCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            application = apps.create_application(
                db, user["id"], body.model_dump(exclude_none=True)
            )
    except DuplicateOfferError as error:
        raise HTTPException(
            status_code=409,
            detail={"message": "Ya tienes esta oferta", "application_id": error.application_id},
        ) from None
    except CareerValidationError as error:
        raise _invalid(error) from None
    _audit(ctx, request, user, "career.create", "career_application", application["id"])
    return application


@router.post("/applications/from-url", status_code=201)
async def create_from_url(
    body: CareerFromUrlRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Lee la oferta desde su enlace (ADR-0038) y crea la candidatura. Sin IA: los datos que la
    página publica como JobPosting se rellenan solos; el resto lo propone «Extraer con IA»."""
    validate_origin(request, ctx)
    settings = ctx.settings
    if not settings.career_url_fetch_enabled:
        raise HTTPException(status_code=403, detail="La lectura de enlaces está desactivada")
    url = body.url.strip()
    with ctx.database.connect() as db:
        existing = apps.application_for_url(db, user["id"], url)
    if existing:
        raise HTTPException(
            status_code=409,
            detail={"message": "Ya tienes esta oferta", "application_id": existing},
        )
    key = f"career-fetch:{user['id']}"
    if ctx.chat_limiter.is_limited(key):
        raise HTTPException(
            status_code=429,
            detail="Demasiadas lecturas de enlaces seguidas. Espera un momento.",
            headers={"Retry-After": "30"},
        )
    ctx.chat_limiter.record(key)
    try:
        offer = await fetch.fetch_offer(
            url,
            timeout=settings.career_fetch_timeout_seconds,
            max_bytes=settings.career_fetch_max_bytes,
            max_text=apps.MAX_OFFER_TEXT,
        )
    except fetch.OfferFetchError as error:
        logger.info(
            "career fetch failed code=%s", error.code, extra={"fields": {"code": error.code}}
        )
        raise HTTPException(
            status_code=422, detail={"code": error.code, "message": str(error)}
        ) from None
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            existing = apps.application_for_url(db, user["id"], url)  # carrera entre dos clics
            if existing:
                raise DuplicateOfferError(existing)
            # Se guarda el enlace que pegó el usuario (el que reconoce y con el que se deduplica
            # sin descargar). Si pega luego el final, el duplicado se detecta por el texto.
            application = apps.create_application(
                db,
                user["id"],
                {"raw_text": offer.text, "source": "url", "url": url, **offer.fields},
            )
    except DuplicateOfferError as error:
        raise HTTPException(
            status_code=409,
            detail={"message": "Ya tienes esta oferta", "application_id": error.application_id},
        ) from None
    except CareerValidationError as error:
        raise _invalid(error) from None
    _audit(ctx, request, user, "career.create_url", "career_application", application["id"])
    return {
        "application": application,
        "fetch": {"method": offer.method, "truncated": offer.truncated, "url": offer.url},
    }


@router.get("/applications/{application_id}")
def get_application(application_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return apps.get_application(db, user["id"], application_id)
    except CareerNotFoundError:
        raise NOT_FOUND from None


@router.patch("/applications/{application_id}")
def update_application(
    application_id: str,
    body: CareerApplicationUpdateRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    data = body.model_dump(exclude_unset=True)
    if body.offer is not None:
        data["offer"] = body.offer.model_dump(exclude_unset=True)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return apps.update_application(db, user["id"], application_id, data)
    except CareerNotFoundError:
        raise NOT_FOUND from None
    except CareerValidationError as error:
        raise _invalid(error) from None


@router.delete("/applications/{application_id}", status_code=204)
def delete_application(
    application_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            apps.delete_application(db, user["id"], application_id)
    except CareerNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "career.delete", "career_application", application_id)
    return Response(status_code=204)


@router.put("/applications/{application_id}/requirements")
def save_requirements(
    application_id: str,
    body: CareerRequirementsRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            result = apps.replace_requirements(
                db, user["id"], application_id, [i.model_dump() for i in body.items]
            )
            if body.extracted_model is not None:
                apps.set_extracted_model(db, result, body.extracted_model)
            return result
    except CareerNotFoundError:
        raise NOT_FOUND from None
    except CareerValidationError as error:
        raise _invalid(error) from None


async def _complete(
    ctx: Ctx,
    user: dict[str, Any],
    body: CareerAssistRequest,
    message: str,
    max_tokens: int,
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        profile = experience_profile(db, user["id"], None, AGENT)
    return await complete_once(
        ctx,
        user,
        rules=assist.RULES,
        message=message,
        screened="",  # oferta y perfil son datos, no preguntas al asistente (AUDIT R3)
        experience="career",
        profile=profile,
        model=body.model or "router",
        temperature=DEFAULT_TEMPERATURE if body.temperature is None else body.temperature,
        task=TASK,
        max_output_tokens=max_tokens,
    )


@router.post("/applications/{application_id}/extract")
async def extract_offer(
    application_id: str,
    body: CareerAssistRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Propuesta de datos y requisitos de la oferta. No se guarda nada."""
    validate_origin(request, ctx)
    _cloud_guard(ctx, body.allow_cloud)
    try:
        with ctx.database.connect() as db:
            application = apps.get_application(db, user["id"], application_id)
    except CareerNotFoundError:
        raise NOT_FOUND from None
    limit = assist.offer_char_limit(ctx.settings.ollama_num_ctx)
    message, cut = assist.extraction_message(application["offer"]["raw_text"], limit)
    result = await _complete(ctx, user, body, message, ctx.settings.output_tokens_default)
    fields, requirements, ignored = (
        ({}, [], 0) if result["refused"] else assist.parse_extraction(result["text"])
    )
    return {
        "fields": fields,
        "requirements": requirements,
        "ignored_lines": ignored,
        "input_truncated": cut,
        "truncated": result.get("truncated", False),
        "refused": result["refused"],
        "model_used": result["model"],
    }


@router.post("/applications/{application_id}/match/suggest")
async def suggest_match(
    application_id: str,
    body: CareerMatchSuggestRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Veredictos propuestos para un lote de requisitos (la interfaz pide los lotes en orden).
    Solo se envían al modelo los elementos del perfil relacionados con ese lote."""
    validate_origin(request, ctx)
    _cloud_guard(ctx, body.allow_cloud)
    try:
        with ctx.database.connect() as db:
            application = apps.get_application(db, user["id"], application_id)
            # Lo pendiente de verificar nunca llega al modelo ni puede ser evidencia.
            items = [i for i in prof.list_items(db, user["id"]) if not i["needs_verification"]]
    except CareerNotFoundError:
        raise NOT_FOUND from None
    wanted = set(body.positions)
    batch = [r for r in application["offer"]["requirements"] if r["position"] in wanted]
    if len(batch) != len(wanted):
        raise HTTPException(status_code=422, detail="Hay requisitos que no existen en esta oferta")
    selected = assist.select_items(batch, items)
    if not selected:
        # Nada relacionado en el perfil: no hace falta preguntar al modelo.
        return {
            "verdicts": [
                {
                    "position": r["position"],
                    "verdict": "sin_datos",
                    "evidence": [],
                    "note": "El perfil no tiene elementos relacionados",
                    "origin": "sistema",
                }
                for r in batch
            ],
            "ignored_lines": 0,
            "items_sent": [],
            "truncated": False,
            "refused": False,
            "model_used": None,
        }
    message = assist.match_message(batch, selected)
    result = await _complete(ctx, user, body, message, ctx.settings.output_tokens_short)
    sent = {i["id"] for i in selected}
    verdicts, ignored = (
        ([], 0) if result["refused"] else assist.parse_verdicts(result["text"], wanted, sent)
    )
    return {
        "verdicts": verdicts,
        "ignored_lines": ignored,
        "items_sent": sorted(sent),
        "truncated": result.get("truncated", False),
        "refused": result["refused"],
        "model_used": result["model"],
    }


@router.post("/applications/{application_id}/match")
def save_match(
    application_id: str,
    body: CareerMatchRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Guarda el análisis revisado por el usuario. La puntuación la calcula el servidor."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            result = apps.save_match(
                db,
                user["id"],
                application_id,
                [v.model_dump() for v in body.verdicts],
                body.model,
                body.requirements_revision,
            )
    except CareerNotFoundError:
        raise NOT_FOUND from None
    except CareerValidationError as error:
        raise _invalid(error) from None
    _audit(ctx, request, user, "career.match", "career_application", application_id)
    return result
