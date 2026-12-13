"""Proyectos personales (ADR-0027): crear, ver, editar, borrar y mover conversaciones.

Solo el propietario. Un proyecto de otro usuario responde 404, igual que uno inexistente. La
organización de documentos de un proyecto exige ser miembro con `documents:read` al guardarla, y
el chat lo vuelve a comprobar en cada mensaje que consulte documentos.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from nexaro_api.deps import Ctx, CurrentUser, check_org_permission, client_ip, validate_origin
from nexaro_api.schemas import (
    ConversationProjectRequest,
    ProjectCreateRequest,
    ProjectUpdateRequest,
)
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from nexaro_core.organizations import get_membership, has_permission
from products.personal_ai import projects as store
from products.personal_ai.agents import TOOL_PERMISSIONS
from products.personal_ai.documents import list_documents
from products.personal_ai.projects import ProjectNotFoundError, ProjectValidationError

router = APIRouter(prefix="/api", tags=["projects"])

NOT_FOUND = HTTPException(status_code=404, detail="Proyecto no encontrado")
CONVERSATION_NOT_FOUND = HTTPException(
    status_code=404, detail="Conversación o proyecto no encontrado"
)


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: str) -> None:
    """Sin nombre ni instrucciones: son contenido del usuario."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="project",
            target_id=target,
            ip=client_ip(request),
        )


def _check_documents(
    ctx: Ctx, request: Request, user: dict[str, Any], data: dict[str, Any]
) -> None:
    organization_id = data.get("document_organization_id")
    if organization_id:
        check_org_permission(ctx, request, user, organization_id, TOOL_PERMISSIONS["documents"])


@router.get("/projects")
def list_projects(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"projects": store.list_projects(db, user["id"])}


@router.post("/projects", status_code=201)
def create_project(
    body: ProjectCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    data = body.model_dump()
    _check_documents(ctx, request, user, data)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            project = store.create_project(db, user["id"], data)
    except ProjectValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "project.create", project["id"])
    return project


@router.get("/projects/{project_id}")
def get_project(project_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            project = store.get_project(db, user["id"], project_id)
            project["conversations"] = store.project_conversations(db, user["id"], project_id)
            # Documentos del proyecto (ADR-0059): solo si sigue pudiendo leer los de su
            # organización; si perdió el acceso, `null` (la lista no se revela, el proyecto sí).
            project["documents"] = None
            organization_id = project.get("document_organization_id")
            if organization_id:
                membership = get_membership(db, user["id"], organization_id)
                if membership is not None and has_permission(
                    db, membership, TOOL_PERMISSIONS["documents"]
                ):
                    project["documents"] = list_documents(db, organization_id, project_id)
    except ProjectNotFoundError:
        raise NOT_FOUND from None
    return project


@router.patch("/projects/{project_id}")
def update_project(
    project_id: str, body: ProjectUpdateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    changes = body.model_dump(exclude_unset=True)
    _check_documents(ctx, request, user, changes)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            project = store.update_project(db, user["id"], project_id, changes)
    except ProjectNotFoundError:
        raise NOT_FOUND from None
    except ProjectValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "project.update", project_id)
    return project


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    """Las conversaciones del proyecto NO se borran: quedan sin proyecto."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            store.delete_project(db, user["id"], project_id)
    except ProjectNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "project.delete", project_id)
    return Response(status_code=204)


@router.put("/conversations/{conversation_id}/project")
def set_conversation_project(
    conversation_id: str,
    body: ConversationProjectRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Mete una conversación propia en un proyecto propio, o la saca (`project_id: null`)."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            store.set_conversation_project(db, user["id"], conversation_id, body.project_id)
    except ProjectNotFoundError:
        raise CONVERSATION_NOT_FOUND from None
    return {"conversation_id": conversation_id, "project_id": body.project_id}
