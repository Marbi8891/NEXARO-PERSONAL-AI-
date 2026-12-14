"""Registro de herramientas de agentes por organización (Enterprise M6).

- Inventario (contrato y activación): `agents:read`.
- Activar o desactivar una herramienta: `agents:manage`. Queda auditado.

Las herramientas con efectos nacen desactivadas. Desactivar una herramienta corta también los pasos
pendientes: la autorización se repite al ejecutar cada paso.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from nexaro_api.deps import Ctx, OrgAccess, client_ip, require_permission, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime import tools

router = APIRouter(prefix="/api/organizations/{organization_id}/tools", tags=["agent-tools"])

CanRead = Annotated[OrgAccess, Depends(require_permission("agents:read"))]
CanManage = Annotated[OrgAccess, Depends(require_permission("agents:manage"))]


class ToolStateRequest(BaseModel):
    enabled: bool


@router.get("")
def list_tools(organization_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"tools": tools.inventory(db, organization_id)}


@router.put("/{name}")
def set_tool_state(
    organization_id: str,
    name: str,
    body: ToolStateRequest,
    request: Request,
    access: CanManage,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            tools.set_enabled(db, organization_id, name, body.enabled, access.user["id"])
            record_event(
                db,
                "agent_tool.enable" if body.enabled else "agent_tool.disable",
                "success",
                actor_user_id=access.user["id"],
                target_type="agent_tool",
                target_id=name,
                ip=client_ip(request),
                details={"organization": organization_id},
            )
            item = next(t for t in tools.inventory(db, organization_id) if t["name"] == name)
    except tools.ToolNotFoundError:
        raise HTTPException(status_code=404, detail="Herramienta no encontrada") from None
    return item
