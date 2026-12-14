"""Fábrica de software, fase 1: encargos de clientes (ADR-0036).

Todo es del usuario de la sesión: un encargo ajeno responde 404, igual que uno inexistente. La
IA propone requisitos y desgloses (no se guardan); el presupuesto lo calcula el código; la
propuesta se escribe en Writing como borrador del usuario.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from nexaro_api.assist import complete_once, experience_profile, project_context
from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import (
    EngagementCreateRequest,
    EngagementUpdateRequest,
    FactorySuggestRequest,
    QuoteDraftRequest,
    RequirementsRequest,
    WorkItemsRequest,
)
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.factory import assist, quote
from products.factory import service as svc
from products.factory.quote import QuoteDraftConflictError, QuoteDraftNotFoundError
from products.factory.service import (
    EngagementNotFoundError,
    FactoryValidationError,
    OrganizationNotFoundError,
)
from products.personal_ai import projects
from products.personal_ai.projects import ProjectNotFoundError, ProjectValidationError
from products.writing import documents as writing
from products.writing.documents import WritingNotFoundError

router = APIRouter(prefix="/api/factory", tags=["factory"])

NOT_FOUND = HTTPException(status_code=404, detail="Encargo no encontrado")
ORG_NOT_FOUND = HTTPException(status_code=404, detail="Organización no encontrada")
DRAFT_NOT_FOUND = HTTPException(status_code=404, detail="Borrador no encontrado")


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: str) -> None:
    """Sin cliente, brief ni importes: son del usuario."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="factory_engagement",
            target_id=target,
            ip=client_ip(request),
        )


def _defaults(ctx: Ctx) -> dict[str, int]:
    settings = ctx.settings
    return {
        "hourly_rate_cents": round(settings.factory_hourly_rate * 100),
        "contingency_pct": settings.factory_contingency_percent,
        "vat_bp": round(settings.factory_vat_percent * 100),
    }


def _new_project(db: Any, user_id: str, body: EngagementCreateRequest) -> str:
    """Proyecto propio para el encargo («Título (Cliente)»); si el nombre ya existe, numera."""
    base = f"{body.title} ({body.client_name})"[:74]
    for attempt in range(1, 6):
        name = base if attempt == 1 else f"{base} {attempt}"
        try:
            project = projects.create_project(
                db, user_id, {"name": name, "description": f"Encargo de {body.client_name}"[:500]}
            )
            return str(project["id"])
        except ProjectValidationError as error:
            if "nombre" not in str(error):
                raise
    raise FactoryValidationError("No se pudo crear el proyecto: cambia el título")


@router.get("/engagements")
def list_engagements(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"engagements": svc.list_engagements(db, user["id"])}


@router.post("/engagements", status_code=201)
def create_engagement(
    body: EngagementCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    data = body.model_dump(exclude={"create_project"}, exclude_none=True)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            if body.project_id:
                projects.get_project(db, user["id"], body.project_id)  # ajeno: 404
            elif body.create_project:
                data["project_id"] = _new_project(db, user["id"], body)
            engagement = svc.create_engagement(db, user["id"], data, _defaults(ctx))
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except OrganizationNotFoundError:
        raise ORG_NOT_FOUND from None
    except (FactoryValidationError, ProjectValidationError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "factory.create", engagement["id"])
    return engagement


@router.get("/engagements/{engagement_id}")
def get_engagement(engagement_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return svc.get_engagement(db, user["id"], engagement_id)
    except EngagementNotFoundError:
        raise NOT_FOUND from None


@router.patch("/engagements/{engagement_id}")
def update_engagement(
    engagement_id: str,
    body: EngagementUpdateRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            if body.project_id:
                projects.get_project(db, user["id"], body.project_id)  # ajeno: 404
            return svc.update_engagement(
                db, user["id"], engagement_id, body.model_dump(exclude_unset=True)
            )
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except OrganizationNotFoundError:
        raise ORG_NOT_FOUND from None
    except FactoryValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.delete("/engagements/{engagement_id}", status_code=204)
def delete_engagement(
    engagement_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> Response:
    """Borra el encargo, sus requisitos y su desglose. El proyecto y la propuesta en Writing
    son del usuario y se conservan."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            svc.delete_engagement(db, user["id"], engagement_id)
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "factory.delete", engagement_id)
    return Response(status_code=204)


@router.put("/engagements/{engagement_id}/requirements")
def save_requirements(
    engagement_id: str, body: RequirementsRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return svc.replace_requirements(
                db, user["id"], engagement_id, [i.model_dump() for i in body.items]
            )
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except FactoryValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.put("/engagements/{engagement_id}/work-items")
def save_work_items(
    engagement_id: str, body: WorkItemsRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return svc.replace_work_items(
                db, user["id"], engagement_id, [i.model_dump() for i in body.items]
            )
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except FactoryValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


async def _suggest(
    engagement_id: str, body: FactorySuggestRequest, user: dict[str, Any], ctx: Ctx, task: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        with ctx.database.connect() as db:
            engagement = svc.get_engagement(db, user["id"], engagement_id)
            project = project_context(db, user["id"], engagement["project_id"])
            profile = experience_profile(db, user["id"], project, "productivity")
        message = assist.context_message(engagement, task)
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except FactoryValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    result = await complete_once(
        ctx,
        user,
        rules=assist.RULES,
        message=message,
        screened="",  # el brief son datos del usuario, no una pregunta al asistente
        experience="factory",
        model=body.model or (project or {}).get("model"),
        profile=profile,
        project=project,
        temperature=body.temperature,
    )
    return engagement, result


@router.post("/engagements/{engagement_id}/requirements/suggest")
async def suggest_requirements(
    engagement_id: str,
    body: FactorySuggestRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Propuesta de requisitos a partir del brief. No se guarda nada."""
    validate_origin(request, ctx)
    _, result = await _suggest(engagement_id, body, user, ctx, assist.REQUIREMENTS_TASK)
    items, ignored = ([], 0) if result["refused"] else assist.parse_requirements(result["text"])
    return {
        "items": items,
        "ignored_lines": ignored,
        "refused": result["refused"],
        "model_used": result["model"],
        "truncated": result.get("truncated", False),
    }


@router.post("/engagements/{engagement_id}/work-items/suggest")
async def suggest_work_items(
    engagement_id: str,
    body: FactorySuggestRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Propuesta de desglose con horas a partir del brief y los requisitos. No se guarda."""
    validate_origin(request, ctx)
    _, result = await _suggest(engagement_id, body, user, ctx, assist.WORK_TASK)
    items, ignored = ([], 0) if result["refused"] else assist.parse_work_items(result["text"])
    return {
        "items": items,
        "ignored_lines": ignored,
        "refused": result["refused"],
        "model_used": result["model"],
        "truncated": result.get("truncated", False),
    }


@router.post("/engagements/{engagement_id}/proposal")
def create_proposal(
    engagement_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Escribe la propuesta en Writing (tipo «propuesta», en el proyecto del encargo). Si ya
    existe, la actualiza: Writing guarda la versión anterior. Sin IA: solo datos guardados."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            engagement = svc.get_engagement(db, user["id"], engagement_id)
            content = svc.proposal_markdown(engagement)
            title = f"Propuesta: {engagement['title']}"[:200]
            document = None
            if engagement["proposal_document_id"]:
                try:
                    document = writing.update_document(
                        db,
                        user["id"],
                        engagement["proposal_document_id"],
                        # Sigue al proyecto actual del encargo si se cambió.
                        {
                            "title": title,
                            "content": content,
                            "project_id": engagement["project_id"],
                        },
                    )
                except WritingNotFoundError:
                    document = None
            created = document is None
            if document is None:
                document = writing.create_document(
                    db,
                    user["id"],
                    {
                        "title": title,
                        "kind": "proposal",
                        "content": content,
                        "project_id": engagement["project_id"],
                    },
                )
                svc.set_proposal(db, user["id"], engagement_id, document["id"])
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "factory.proposal", engagement_id)
    return {"document_id": document["id"], "created": created, "version": document["version"]}


# --- borradores de presupuesto (modo QUOTE, ADR-EAP-004) ---------------------------------------
# El agente de presupuestos crea borradores desde el motor de EAP; aquí una persona también puede
# guardarlos, y solo una persona los aplica al encargo o los descarta.


@router.get("/engagements/{engagement_id}/quote-drafts")
def list_quote_drafts(engagement_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return {"drafts": quote.list_drafts(db, user["id"], engagement_id)}
    except EngagementNotFoundError:
        raise NOT_FOUND from None


@router.post("/engagements/{engagement_id}/quote-drafts", status_code=201)
def create_quote_draft(
    engagement_id: str, body: QuoteDraftRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            draft = quote.create_draft(
                db,
                user["id"],
                engagement_id,
                [i.model_dump() for i in body.requirements],
                [i.model_dump() for i in body.work_items],
                source="user",
            )
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except FactoryValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "factory.quote_draft.create", engagement_id)
    return draft


@router.get("/engagements/{engagement_id}/quote-drafts/{draft_id}")
def get_quote_draft(
    engagement_id: str, draft_id: str, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return quote.get_draft(db, user["id"], engagement_id, draft_id)
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except QuoteDraftNotFoundError:
        raise DRAFT_NOT_FOUND from None


@router.post("/engagements/{engagement_id}/quote-drafts/{draft_id}/apply")
def apply_quote_draft(
    engagement_id: str, draft_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Copia requisitos y desglose del borrador al encargo. Los importes siguen saliendo de la
    tarifa, los imprevistos y el IVA del encargo. 409 si el encargo cambió desde el borrador."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            engagement = quote.apply_draft(db, user["id"], engagement_id, draft_id)
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except QuoteDraftNotFoundError:
        raise DRAFT_NOT_FOUND from None
    except QuoteDraftConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    _audit(ctx, request, user, "factory.quote_draft.apply", engagement_id)
    return engagement


@router.post("/engagements/{engagement_id}/quote-drafts/{draft_id}/discard", status_code=204)
def discard_quote_draft(
    engagement_id: str, draft_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            quote.discard_draft(db, user["id"], engagement_id, draft_id)
    except EngagementNotFoundError:
        raise NOT_FOUND from None
    except QuoteDraftNotFoundError:
        raise DRAFT_NOT_FOUND from None
    except QuoteDraftConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    _audit(ctx, request, user, "factory.quote_draft.discard", engagement_id)
    return Response(status_code=204)
