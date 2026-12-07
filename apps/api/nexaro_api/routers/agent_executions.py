"""Ejecución de operaciones de agentes en el servicio aislado (APEX M3, opción B).

Orden de cada ejecución:

1. La ejecución debe estar activada (`AGENT_EXECUTION_ENABLED`). Si no lo está, la ruta
   responde 404.
2. Se exige sesión de navegador y `Origin` válido.
3. El proyecto debe ser del usuario (en la BD) y su workspace debe estar provisionado.
4. El servidor construye el `argv` a partir de una operación tipada: no hay comandos libres.
5. Se consume la aprobación de M2 para EXACTAMENTE esa operación. Es atómica y de un solo uso:
   se gasta aunque después falle el ejecutor.
6. La petición va al ejecutor por el socket. El backend nunca crea procesos.
7. Se audita sin argumentos ni salida.
"""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import ExecutionRequest
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime import approvals, executor_client
from products.agent_runtime.approvals import Operation
from products.agent_runtime.operations import TOOL, OperationError, build_argv
from products.agent_runtime.workspaces import Workspace, WorkspaceError, ensure_root, workspace_key
from products.personal_ai import projects as project_store
from products.personal_ai.projects import ProjectNotFoundError

router = APIRouter(prefix="/api", tags=["agent-runtime"])

_DISABLED = "Ejecución de agentes desactivada"


@router.get("/agent/execution")
def execution_status(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    """Si la ejecución está activada y qué comprobó el ejecutor sobre su propio sandbox."""
    if not ctx.settings.agent_execution_enabled:
        return {"enabled": False, "executor": None}
    try:
        status = executor_client.status(ctx.settings.agent_executor_socket)
    except executor_client.ExecutorError:
        return {"enabled": True, "executor": {"reachable": False}}
    return {"enabled": True, "executor": {"reachable": True, **status}}


def _audit(
    ctx: Ctx,
    request: Request,
    user: dict[str, Any],
    project_id: str,
    outcome: Literal["success", "failure", "denied"],
    details: dict[str, Any],
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            "agent_execution.run",
            outcome,
            actor_user_id=user["id"],
            target_type="project",
            target_id=project_id,
            ip=client_ip(request),
            details=details,
        )


@router.post("/projects/{project_id}/executions")
def run_operation(
    project_id: str, body: ExecutionRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    settings = ctx.settings
    if not settings.agent_execution_enabled:
        raise HTTPException(status_code=404, detail=_DISABLED)
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            project_store.get_project(db, user["id"], project_id)
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    try:
        argv = build_argv(body.operation, body.params)
    except OperationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    try:
        root = ensure_root(settings.workspace_root)
        Workspace.open(root, user["id"], project_id, create=False)
    except WorkspaceError:
        raise HTTPException(status_code=404, detail="Workspace no provisionado") from None
    except (OSError, ValueError):
        raise HTTPException(status_code=503, detail="Workspace no disponible") from None

    op = Operation(user["id"], project_id, TOOL, body.operation, body.params)
    base = {"approval_id": body.approval_id, "operation": body.operation}
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            approvals.consume(db, body.approval_id, op)
    except approvals.ApprovalDenied:
        _audit(ctx, request, user, project_id, "denied", base)
        raise HTTPException(status_code=403, detail="Operación no aprobada") from None

    try:
        result = executor_client.run(
            settings.agent_executor_socket,
            workspace_key=workspace_key(user["id"], project_id),
            argv=argv,
            timeout_seconds=settings.agent_execution_timeout_seconds,
            max_output_bytes=settings.agent_execution_max_output_bytes,
        )
    except executor_client.ExecutorRejected as exc:
        _audit(ctx, request, user, project_id, "failure", {**base, "error": exc.code})
        raise HTTPException(status_code=503, detail=f"Ejecutor: {exc.code}") from None
    except executor_client.ExecutorError:
        _audit(ctx, request, user, project_id, "failure", {**base, "error": "unavailable"})
        raise HTTPException(status_code=503, detail="Ejecutor no disponible") from None

    summary = {
        "exit_code": result.exit_code,
        "signal": result.signal,
        "truncated": result.truncated,
        "timed_out": result.timed_out,
        "duration_ms": round(result.duration_seconds * 1000),
    }
    _audit(ctx, request, user, project_id, "success", {**base, **summary})
    return {
        **summary,
        "stdout": result.stdout.decode("utf-8", errors="replace"),
        "stderr": result.stderr.decode("utf-8", errors="replace"),
    }
