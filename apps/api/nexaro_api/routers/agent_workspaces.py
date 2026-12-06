"""Provisionamiento autenticado de workspaces privados para proyectos."""

import os
import stat
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_core.audit import record_event
from products.agent_runtime.workspaces import workspace_for_project
from products.personal_ai import projects as project_store
from products.personal_ai.projects import ProjectNotFoundError

router = APIRouter(prefix="/api/projects", tags=["agent-runtime"])


@router.post("/{project_id}/workspace", status_code=201)
def provision_project_workspace(
    project_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Provisiona el workspace del proyecto autenticado; no ejecuta herramientas ni código."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            project_store.get_project(db, user["id"], project_id)
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None

    root = ctx.database.path.parent / "agent-workspaces"
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        metadata = root.lstat()
        if not stat.S_ISDIR(metadata.st_mode):
            raise OSError("La raíz de workspaces no es un directorio real")
        os.chmod(root, 0o700, follow_symlinks=False)
        workspace_for_project(root, user["id"], project_id)
    except (OSError, ValueError):
        raise HTTPException(
            status_code=503, detail="No se pudo provisionar el workspace"
        ) from None

    with ctx.database.connect() as db:
        record_event(
            db,
            "agent_workspace.provision",
            "success",
            actor_user_id=user["id"],
            target_type="project",
            target_id=project_id,
            ip=client_ip(request),
        )
    return {"project_id": project_id, "status": "ready"}
