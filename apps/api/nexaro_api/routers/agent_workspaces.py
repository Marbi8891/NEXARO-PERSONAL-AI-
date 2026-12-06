"""Workspaces privados de proyecto (APEX M1): provisión y archivos, solo para su propietario.

Cada petición comprueba en la base de datos que el proyecto pertenece al usuario autenticado
(un proyecto ajeno responde 404, igual que uno inexistente) y solo entonces abre su workspace.
Ningún identificador ni ruta del cliente se usa para construir la ruta del workspace; las rutas
de archivo se validan y recorren sin seguir enlaces (products/agent_runtime/workspaces.py).
No ejecuta herramientas ni código: eso exige aprobaciones del servidor y un sandbox (M2/M3).
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import WorkspaceWriteRequest
from nexaro_core.audit import record_event
from products.agent_runtime.workspaces import (
    Limits,
    Workspace,
    WorkspaceError,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspacePathError,
    WorkspaceUnavailableError,
    ensure_root,
)
from products.personal_ai import projects as project_store
from products.personal_ai.projects import ProjectNotFoundError

router = APIRouter(prefix="/api/projects", tags=["agent-runtime"])

PathQuery = Annotated[str, Query(max_length=512)]

STATUS: dict[type[WorkspaceError], int] = {
    WorkspacePathError: 400,
    WorkspaceNotFoundError: 404,
    WorkspaceLimitError: 413,
    WorkspaceUnavailableError: 503,
}


def _error(exc: WorkspaceError) -> HTTPException:
    return HTTPException(status_code=STATUS.get(type(exc), 400), detail=str(exc))


def _limits(ctx: Ctx) -> Limits:
    settings = ctx.settings
    return Limits(
        max_file_bytes=settings.agent_workspace_max_file_bytes,
        quota_bytes=settings.agent_workspace_quota_bytes,
        max_entries=settings.agent_workspace_max_entries,
    )


def _workspace(ctx: Ctx, user: dict[str, Any], project_id: str, *, create: bool) -> Workspace:
    """Ownership en la base de datos y, después, el workspace confinado de esa pareja."""
    try:
        with ctx.database.connect() as db:
            project_store.get_project(db, user["id"], project_id)
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    try:
        root = ensure_root(ctx.settings.workspace_root)
        return Workspace.open(root, user["id"], project_id, create=create, limits=_limits(ctx))
    except WorkspaceError as exc:
        raise _error(exc) from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Workspace no disponible") from None


def _audit(
    ctx: Ctx, request: Request, user: dict[str, Any], action: str, project_id: str, **extra: Any
) -> None:
    # Solo metadatos: nunca el contenido de los archivos.
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="project",
            target_id=project_id,
            ip=client_ip(request),
            details=extra or None,
        )


@router.post("/{project_id}/workspace", status_code=201)
def provision_project_workspace(
    project_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Provisiona (idempotente) el workspace del proyecto; no ejecuta herramientas ni código."""
    validate_origin(request, ctx)
    _workspace(ctx, user, project_id, create=True)
    _audit(ctx, request, user, "agent_workspace.provision", project_id)
    return {"project_id": project_id, "status": "ready"}


@router.get("/{project_id}/workspace")
def workspace_status(project_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        workspace = _workspace(ctx, user, project_id, create=False)
    except HTTPException as exc:
        if exc.status_code == 404 and exc.detail == "Workspace no provisionado":
            return {"project_id": project_id, "status": "absent"}
        raise
    used, entries = workspace.usage()
    limits = workspace.limits
    return {
        "project_id": project_id,
        "status": "ready",
        "usage": {"bytes": used, "entries": entries},
        "limits": {
            "max_file_bytes": limits.max_file_bytes,
            "quota_bytes": limits.quota_bytes,
            "max_entries": limits.max_entries,
        },
    }


@router.get("/{project_id}/workspace/files")
def list_workspace_files(
    project_id: str, user: CurrentUser, ctx: Ctx, path: PathQuery = ""
) -> dict[str, Any]:
    workspace = _workspace(ctx, user, project_id, create=False)
    try:
        entries = workspace.list_dir(path)
    except WorkspaceError as exc:
        raise _error(exc) from None
    return {
        "path": path,
        "entries": [{"name": e.name, "kind": e.kind, "size": e.size} for e in entries],
    }


@router.get("/{project_id}/workspace/file")
def read_workspace_file(
    project_id: str, user: CurrentUser, ctx: Ctx, path: PathQuery
) -> dict[str, Any]:
    workspace = _workspace(ctx, user, project_id, create=False)
    try:
        data = workspace.read_file(path)
    except WorkspaceError as exc:
        raise _error(exc) from None
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="El archivo no es texto UTF-8") from None
    return {"path": path, "size": len(data), "content": content}


@router.put("/{project_id}/workspace/file")
def write_workspace_file(
    project_id: str,
    body: WorkspaceWriteRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    workspace = _workspace(ctx, user, project_id, create=False)
    data = body.content.encode("utf-8")
    try:
        workspace.write_file(body.path, data)
    except WorkspaceError as exc:
        raise _error(exc) from None
    _audit(ctx, request, user, "agent_workspace.write", project_id, path=body.path, size=len(data))
    return {"path": body.path, "size": len(data)}


@router.delete("/{project_id}/workspace/file", status_code=204)
def delete_workspace_file(
    project_id: str, request: Request, user: CurrentUser, ctx: Ctx, path: PathQuery
) -> None:
    validate_origin(request, ctx)
    workspace = _workspace(ctx, user, project_id, create=False)
    try:
        workspace.delete(path)
    except WorkspaceError as exc:
        raise _error(exc) from None
    _audit(ctx, request, user, "agent_workspace.delete", project_id, path=path)
