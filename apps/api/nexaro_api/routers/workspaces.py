"""Workspaces y Patch Engine supervisado (ADR-0043).

Los agentes solo proponen PatchSets. El backend valida y aplica únicamente el hash que una
persona ha aprobado. Los workspaces asociados a proyectos reutilizan el directorio aislado del
Agent Runtime; no aceptan rutas de filesystem enviadas por el navegador.
"""
from typing import Any, NoReturn

from fastapi import APIRouter, HTTPException, Query, Request

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import (
    PatchApprovalRequest,
    PatchSetCreateRequest,
    WorkspaceCreateRequest,
)
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime.workspaces import Workspace, WorkspaceError, ensure_root, workspace_key
from products.factory import patch_engine as engine
from products.personal_ai import projects
from products.personal_ai.projects import ProjectNotFoundError

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _audit(
    ctx: Ctx,
    request: Request,
    user: dict[str, Any],
    action: str,
    target_type: str,
    target_id: str,
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type=target_type,
            target_id=target_id,
            ip=client_ip(request),
        )


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Workspace o PatchSet no encontrado")


def _raise(error: engine.PatchError) -> NoReturn:
    if isinstance(error, (engine.WorkspaceNotFoundError, engine.PatchNotFoundError)):
        raise _not_found() from None
    if isinstance(error, engine.PatchConflictError):
        raise HTTPException(status_code=409, detail=str(error)) from None
    raise HTTPException(status_code=422, detail=str(error)) from None


@router.get("")
def list_workspaces(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"workspaces": engine.list_workspaces(db, user["id"])}


@router.post("", status_code=201)
def create_workspace(
    body: WorkspaceCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        root = ensure_root(ctx.settings.workspace_root)
        with ctx.database.connect() as db:
            begin_write(db)
            if body.project_id:
                projects.get_project(db, user["id"], body.project_id)
                existing = db.execute(
                    "SELECT id FROM factory_workspaces WHERE owner_user_id = ? AND project_id = ?",
                    (user["id"], body.project_id),
                ).fetchone()
                if existing is not None:
                    return engine.get_workspace(db, user["id"], existing["id"])
                # Reutiliza el workspace ya aislado por usuario/proyecto del Agent Runtime.
                Workspace.open(root, user["id"], body.project_id, create=True)
                relative_path = workspace_key(user["id"], body.project_id)
            else:
                relative_path = None
            workspace = engine.create_workspace(
                db,
                user["id"],
                root,
                body.name,
                body.project_id,
                relative_path,
            )
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except WorkspaceError:
        raise HTTPException(status_code=503, detail="Workspace no disponible") from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Workspace no disponible") from None
    except engine.PatchError as error:
        _raise(error)
    _audit(ctx, request, user, "workspace.create", "workspace", workspace["id"])
    return workspace


@router.get("/{workspace_id}")
def get_workspace(workspace_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return engine.get_workspace(db, user["id"], workspace_id)
    except engine.PatchError as error:
        _raise(error)


@router.get("/{workspace_id}/files")
def list_workspace_files(
    workspace_id: str,
    user: CurrentUser,
    ctx: Ctx,
    path: str = Query(default="", max_length=240),
) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            items = engine.list_workspace_files(
                db, user["id"], workspace_id, ctx.settings.workspace_root, path
            )
            return {"files": items}
    except engine.PatchError as error:
        _raise(error)


@router.get("/{workspace_id}/files/content")
def read_workspace_file(
    workspace_id: str,
    user: CurrentUser,
    ctx: Ctx,
    path: str = Query(min_length=1, max_length=240),
) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return engine.read_workspace_file(
                db, user["id"], workspace_id, ctx.settings.workspace_root, path
            )
    except engine.PatchError as error:
        _raise(error)


@router.post("/{workspace_id}/patches", status_code=201)
def propose_patch(
    workspace_id: str,
    body: PatchSetCreateRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            patch = engine.create_patch_set(
                db,
                user["id"],
                workspace_id,
                ctx.settings.workspace_root,
                summary=body.summary,
                task_id=body.task_id,
                operations=[item.model_dump() for item in body.operations],
            )
    except engine.PatchError as error:
        _raise(error)
    _audit(ctx, request, user, "workspace.patch.propose", "patch_set", patch["id"])
    return patch


@router.get("/{workspace_id}/patches/{patch_id}")
def get_patch(
    workspace_id: str, patch_id: str, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            patch = engine.get_patch_set(db, user["id"], workspace_id, patch_id)
            patch["diff"] = engine.patch_diff(
                db, user["id"], workspace_id, patch_id, ctx.settings.workspace_root
            )
            return patch
    except engine.PatchError as error:
        _raise(error)


@router.post("/{workspace_id}/patches/{patch_id}/approve")
def approve_patch(
    workspace_id: str,
    patch_id: str,
    body: PatchApprovalRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            patch = engine.approve_patch_set(
                db, user["id"], workspace_id, patch_id, body.patch_hash
            )
    except engine.PatchError as error:
        _raise(error)
    _audit(ctx, request, user, "workspace.patch.approve", "patch_set", patch_id)
    return patch


@router.post("/{workspace_id}/patches/{patch_id}/apply")
def apply_patch(
    workspace_id: str,
    patch_id: str,
    body: PatchApprovalRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    backup_root = ctx.settings.database_path.parent / "patch_backups"
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            patch = engine.apply_patch_set(
                db,
                user["id"],
                workspace_id,
                patch_id,
                ctx.settings.workspace_root,
                backup_root,
                body.patch_hash,
            )
    except engine.PatchError as error:
        _raise(error)
    _audit(ctx, request, user, "workspace.patch.apply", "patch_set", patch_id)
    return patch
