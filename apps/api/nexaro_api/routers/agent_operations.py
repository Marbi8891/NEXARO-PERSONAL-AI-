"""API autenticada para ejecutar operaciones tipadas del Agent Runtime."""

import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime.execution import (
    ToolExecutionEngine, ToolRequest, execute_and_record, get_operation, operation_public,
)
from products.agent_runtime.roles import route_task

router = APIRouter(prefix="/api/agent-operations", tags=["agent-runtime"])


class RouteRequest(BaseModel):
    task: str = Field(min_length=1, max_length=12_000)


class OperationRequest(BaseModel):
    tool: Literal["filesystem", "git", "testing", "github", "docker", "terminal"]
    action: Literal["list", "read", "status", "diff", "pytest", "ruff", "create_pr", "ps", "run"]
    path: str | None = Field(default=None, max_length=512)
    approved: bool = False


@router.post("/route")
def route_operation(
    body: RouteRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    route = route_task(body.task)
    return {
        "role": route.role.value,
        "workflow": [role.value for role in route.workflow],
        "reason": route.reason,
        "allowed_tools": list(route.allowed_tools),
        "configured_tools": list(route.configured_tools),
        "blocked_tools": list(route.blocked_tools),
    }


@router.post("", status_code=201)
def run_operation(
    body: OperationRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """El backend ejecuta una acción cerrada; no acepta comandos ni argumentos shell del modelo."""
    validate_origin(request, ctx)
    rate_key = f"agent-runtime:{user['id']}"
    if ctx.chat_limiter.is_limited(rate_key):
        raise HTTPException(status_code=429, detail="Demasiadas operaciones; espera un minuto.")
    ctx.chat_limiter.record(rate_key)
    workspace = os.environ.get("NEXARO_AGENT_WORKSPACE_ROOT")
    if not workspace:
        raise HTTPException(
            status_code=503,
            detail="NEXARO_AGENT_WORKSPACE_ROOT no está configurado",
        )
    try:
        engine = ToolExecutionEngine(Path(workspace))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail="Workspace de agentes no disponible") from error

    with ctx.database.connect() as db:
        begin_write(db)
        operation = execute_and_record(
            db, user["id"], ToolRequest(body.tool, body.action, body.path, body.approved), engine
        )
        record_event(
            db, "agent.operation",
            "success" if operation.status.value == "VERIFIED" else
            "failure" if operation.status.value == "FAILED" else "denied",
            actor_user_id=user["id"], target_type="agent_operation", target_id=operation.id,
            ip=client_ip(request),
            details={"tool": body.tool, "action": body.action},
        )
    return operation_public(operation)


@router.get("/{operation_id}")
def read_operation(
    operation_id: str, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        operation = get_operation(db, user["id"], operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Operación no encontrada")
    return operation_public(operation)
