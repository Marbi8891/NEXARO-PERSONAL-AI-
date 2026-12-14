"""Servidores y herramientas MCP (Enterprise M6b, ADR-EAP-005). Solo administradores de la
plataforma: los servidores son de la instancia (declarados en Compose), no de una organización.

- Ver servidores configurados y si responden.
- Descubrir: `tools/list` de un servidor → herramientas `unclassified` (o de vuelta a
  `unclassified` si cambió su esquema).
- Clasificar: categoría, riesgo, efectos, idempotencia, permiso y tiempo máximo → `ToolContract`.

Clasificar no activa nada: cada organización la activa (desactivada por defecto) y cada agente la
recibe explícitamente en `registry_tools`.
"""

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import AdminUser, Ctx, client_ip, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime import mcp
from products.agent_runtime.tools import ToolError

router = APIRouter(prefix="/api/admin/mcp", tags=["admin-mcp"])


class ClassifyRequest(BaseModel):
    category: Literal[
        "read", "write", "execute", "communication", "research", "administration", "external"
    ]
    risk: int = Field(ge=1, le=4)  # RiskLevel: 1 bajo … 4 crítico
    side_effects: bool
    idempotent: bool
    required_permission: str = Field(pattern=r"^[a-z_]+:[a-z_]+$")
    timeout_seconds: float = Field(gt=0, le=600)


def _servers(ctx: Ctx) -> dict[str, Any]:
    return mcp.parse_servers(ctx.settings.mcp_servers)


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: str) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="mcp",
            target_id=target,
            ip=client_ip(request),
        )


@router.get("/servers")
async def list_servers(user: AdminUser, ctx: Ctx) -> dict[str, Any]:
    async def probe(path: Any) -> bool:
        try:
            await asyncio.to_thread(mcp.McpClient(path, timeout=3).list_tools)
            return True
        except (mcp.McpUnavailableError, mcp.McpProtocolError):
            return False

    servers = _servers(ctx)
    states = await asyncio.gather(*(probe(p) for p in servers.values()))
    return {
        "servers": [
            {"name": name, "socket": str(path), "reachable": ok}
            for (name, path), ok in zip(servers.items(), states, strict=True)
        ]
    }


@router.post("/servers/{name}/discover")
async def discover(name: str, request: Request, user: AdminUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    servers = _servers(ctx)
    if name not in servers:
        raise HTTPException(status_code=404, detail="Servidor MCP no configurado")
    try:
        listed = await asyncio.to_thread(mcp.McpClient(servers[name]).list_tools)
    except (mcp.McpUnavailableError, mcp.McpProtocolError):
        raise HTTPException(status_code=502, detail="El servidor MCP no responde") from None
    with ctx.database.connect() as db:
        begin_write(db)
        counts = mcp.discover(db, name, listed)
    _audit(ctx, request, user, "mcp.discover", name)
    return counts


@router.get("/tools")
def list_tools(user: AdminUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"tools": mcp.list_tools(db)}


@router.put("/tools/{name}")
def classify(
    name: str, body: ClassifyRequest, request: Request, user: AdminUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            contract = mcp.classify(db, name, body.model_dump(), user["id"])
    except LookupError:
        raise HTTPException(status_code=404, detail="Herramienta MCP no encontrada") from None
    except ToolError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "mcp.classify", name)
    return contract.model_dump(mode="json")
