"""Writing (ADR-0028): documentos propios con versiones y edición asistida.

Solo el propietario: un documento ajeno responde 404, igual que uno inexistente. La asistencia
devuelve una PROPUESTA y no guarda nada: aplicarla es una edición normal del usuario.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from nexaro_api.assist import complete_once, experience_profile, project_context
from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import WritingAssistRequest, WritingCreateRequest, WritingUpdateRequest
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.writing import assist
from products.writing import documents as store
from products.writing.documents import WritingNotFoundError, WritingValidationError

router = APIRouter(prefix="/api/writing", tags=["writing"])

NOT_FOUND = HTTPException(status_code=404, detail="Documento no encontrado")


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: str) -> None:
    """Sin título ni contenido: son del usuario."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="writing_document",
            target_id=target,
            ip=client_ip(request),
        )


@router.get("")
def list_documents(user: CurrentUser, ctx: Ctx, project_id: str | None = None) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"documents": store.list_documents(db, user["id"], project_id)}


@router.post("", status_code=201)
def create_document(
    body: WritingCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            document = store.create_document(db, user["id"], body.model_dump())
    except WritingNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except WritingValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "writing.create", document["id"])
    return document


@router.get("/{document_id}")
def get_document(document_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return store.get_document(db, user["id"], document_id)
    except WritingNotFoundError:
        raise NOT_FOUND from None


@router.patch("/{document_id}")
def update_document(
    document_id: str, body: WritingUpdateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return store.update_document(
                db, user["id"], document_id, body.model_dump(exclude_unset=True)
            )
    except WritingNotFoundError:
        raise NOT_FOUND from None
    except WritingValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            store.delete_document(db, user["id"], document_id)
    except WritingNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "writing.delete", document_id)
    return Response(status_code=204)


@router.get("/{document_id}/versions")
def list_versions(document_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return {"versions": store.list_versions(db, user["id"], document_id)}
    except WritingNotFoundError:
        raise NOT_FOUND from None


@router.post("/{document_id}/versions/{version}/restore")
def restore_version(
    document_id: str, version: int, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return store.restore_version(db, user["id"], document_id, version)
    except WritingNotFoundError:
        raise HTTPException(status_code=404, detail="Versión no encontrada") from None


@router.post("/{document_id}/assist")
async def assist_document(
    document_id: str, body: WritingAssistRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Propuesta para el texto enviado (selección o documento). No se guarda nada."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            document = store.get_document(db, user["id"], document_id)
            project = project_context(db, user["id"], document["project_id"])
            profile = experience_profile(db, user["id"], project, "productivity")
        task = assist.build_task(body.action, tone=body.tone, instruction=body.instruction)
        message = assist.build_user_message(task, body.text, document["kind"])
    except WritingNotFoundError:
        raise NOT_FOUND from None
    except assist.AssistValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    result = await complete_once(
        ctx,
        user,
        rules=assist.WRITING_RULES,
        message=message,
        screened=body.instruction or "",
        experience="writing",
        model=body.model or (project or {}).get("model"),
        profile=profile,
        project=project,
    )
    return {"proposal": result["text"], "refused": result["refused"], "action": body.action}
