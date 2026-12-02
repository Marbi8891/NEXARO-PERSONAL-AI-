"""Project Factory: previsualización e instanciación de plantillas declarativas."""
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from nexaro_api.deps import Ctx, FactoryWriter, client_ip, validate_origin
from nexaro_api.schemas import TemplateInstantiateRequest
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.factory import patch_engine, template_catalog, template_service
from products.personal_ai import projects
from products.personal_ai.projects import ProjectNotFoundError

router = APIRouter(prefix="/api/factory/templates", tags=["project-factory"])


def _audit(
    ctx: Ctx, request: Request, user: dict[str, Any], action: str, workspace_id: str
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="workspace",
            target_id=workspace_id,
            ip=client_ip(request),
        )


@router.get("")
def list_templates() -> dict[str, Any]:
    return {"templates": template_catalog.list_templates()}


@router.get("/{template_id}/{version}")
def preview_template(template_id: str, version: str) -> dict[str, Any]:
    try:
        template = template_catalog.get_template(template_id, version)
    except KeyError:
        raise HTTPException(status_code=404, detail="Plantilla o versión no encontrada") from None
    return template.public(include_files=True)


@router.post("/{template_id}/{version}/instantiate", status_code=201)
def instantiate_template(
    template_id: str,
    version: str,
    body: TemplateInstantiateRequest,
    request: Request,
    user: FactoryWriter,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            if body.project_id:
                projects.get_project(db, user["id"], body.project_id)
            result = template_service.instantiate_template(
                db,
                user["id"],
                ctx.settings.workspace_root,
                template_id=template_id,
                version=version,
                name=body.name,
                project_id=body.project_id,
            )
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except template_service.TemplateError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    except patch_engine.PatchError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "factory.template.instantiate", result["workspace"]["id"])
    return result
