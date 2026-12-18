"""Ejecuciones de agentes de una organización (Enterprise M4, ADR-EAP-002).

- Crear: `agents:run`. El agente es uno de la organización (activo; se guarda su versión vigente,
  con sus límites y su autonomía) o uno integrado (límites por defecto, autonomía L2).
- `orchestrate: true` (M3): el agente coordina; planifica y delega en subejecuciones. Exige un
  agente de organización con `max_delegation_depth >= 1` (por defecto es 0: sin delegación).
- Ver, sus pasos y sus mensajes: `agents:read`.
- Cancelar: `agents:manage` o quien la lanzó. Resolver una ejecución bloqueada: `agents:manage`.

No ser miembro es un 404 de la organización; una ejecución de otra organización, 404.
Con `AGENT_RUNS_ENABLED=false` (por defecto) las ejecuciones se crean y se consultan, pero ningún
paso se ejecuta.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator

from nexaro_api.agent_orchestration import first_steps
from nexaro_api.deps import Ctx, OrgAccess, client_ip, require_permission, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from nexaro_core.observability import request_id_var
from nexaro_core.organizations import has_permission
from products.agent_runtime import engine
from products.agent_runtime.contracts import ExecutionLimits
from products.personal_ai import org_agents
from products.personal_ai.agents import AGENTS
from products.personal_ai.custom_agents import AgentNotFoundError

router = APIRouter(prefix="/api/organizations/{organization_id}/runs", tags=["agent-runs"])

CanRead = Annotated[OrgAccess, Depends(require_permission("agents:read"))]
CanRun = Annotated[OrgAccess, Depends(require_permission("agents:run"))]
CanManage = Annotated[OrgAccess, Depends(require_permission("agents:manage"))]

NOT_FOUND = HTTPException(status_code=404, detail="Ejecución no encontrada")
STATUSES = "^(pending|running|waiting|completed|failed|blocked|cancelled)$"


class RunCreateRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64)
    builtin_agent: str | None = Field(default=None, max_length=64)
    goal: str = Field(min_length=1, max_length=engine.MAX_GOAL_CHARS)
    idempotency_key: str | None = Field(
        default=None, min_length=1, max_length=engine.MAX_IDEMPOTENCY_KEY
    )
    orchestrate: bool = False

    @model_validator(mode="after")
    def _one_agent(self) -> "RunCreateRequest":
        if (self.agent_id is None) == (self.builtin_agent is None):
            raise ValueError("Indica agent_id o builtin_agent, no ambos")
        return self


class RunResolveRequest(BaseModel):
    action: Literal["retry", "fail"]


def _audit(
    ctx: Ctx, request: Request, access: OrgAccess, action: str, org: str, run_id: str
) -> None:
    """Sin el objetivo: es contenido de la organización."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=access.user["id"],
            target_type="agent_run",
            target_id=run_id,
            ip=client_ip(request),
            details={"organization": org},
        )


@router.post("", status_code=201)
def create_run(
    organization_id: str, body: RunCreateRequest, request: Request, access: CanRun, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    limits, autonomy, version = ExecutionLimits(), 2, None
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            if body.agent_id is not None:
                agent = org_agents.get_agent(db, organization_id, body.agent_id)
                if agent["status"] != "active":
                    raise AgentNotFoundError
                limits = ExecutionLimits.model_validate(agent["execution_limits"])
                autonomy, version = agent["autonomy_level"], agent["version"]
            elif body.builtin_agent not in AGENTS:
                raise AgentNotFoundError
            if body.orchestrate and limits.max_delegation_depth < 1:
                raise HTTPException(
                    status_code=422,
                    detail="Solo un agente coordinador con delegación puede orquestar",
                )
            run, created = engine.create_run(
                db,
                organization_id=organization_id,
                goal=body.goal,
                limits=limits,
                autonomy_level=autonomy,
                triggered_by=access.user["id"],
                agent_id=body.agent_id,
                agent_version=version,
                builtin_agent=body.builtin_agent,
                idempotency_key=body.idempotency_key,
                request_id=request_id_var.get(),
                steps=first_steps() if body.orchestrate else (),
            )
    except AgentNotFoundError:
        raise HTTPException(status_code=422, detail="Agente no disponible") from None
    except engine.IdempotencyConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except engine.RunError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    if created:
        _audit(ctx, request, access, "agent_run.create", organization_id, run["id"])
    return {**run, "created": created}


@router.get("")
def list_runs(
    organization_id: str,
    access: CanRead,
    ctx: Ctx,
    status: Annotated[str | None, Query(pattern=STATUSES)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"runs": engine.list_runs(db, organization_id, status=status, limit=limit)}


@router.get("/{run_id}")
def get_run(organization_id: str, run_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            run = engine.get_run(db, organization_id, run_id)
            return {**run, "steps": engine.list_steps(db, organization_id, run_id)}
    except engine.RunNotFoundError:
        raise NOT_FOUND from None


@router.get("/{run_id}/messages")
def get_messages(organization_id: str, run_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return {"messages": engine.list_messages(db, organization_id, run_id)}
    except engine.RunNotFoundError:
        raise NOT_FOUND from None


@router.post("/{run_id}/cancel")
def cancel_run(
    organization_id: str, run_id: str, request: Request, access: CanRead, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            run = engine.get_run(db, organization_id, run_id)
            own = run["triggered_by"] == access.user["id"] and has_permission(
                db, access.membership, "agents:run"
            )
            if not own and not has_permission(db, access.membership, "agents:manage"):
                raise HTTPException(status_code=403, detail="Permiso insuficiente")
            run = engine.cancel_run(db, organization_id, run_id, reason="cancelled_by_user")
    except engine.RunNotFoundError:
        raise NOT_FOUND from None
    except engine.RunError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    _audit(ctx, request, access, "agent_run.cancel", organization_id, run_id)
    return run


@router.post("/{run_id}/resolve")
def resolve_run(
    organization_id: str,
    run_id: str,
    body: RunResolveRequest,
    request: Request,
    access: CanManage,
    ctx: Ctx,
) -> dict[str, Any]:
    """Decisión humana sobre una ejecución bloqueada (efecto incierto, sin manejador...)."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            run = engine.resolve_blocked(db, organization_id, run_id, action=body.action)
    except engine.RunNotFoundError:
        raise NOT_FOUND from None
    except engine.RunError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    _audit(ctx, request, access, f"agent_run.resolve_{body.action}", organization_id, run_id)
    return run
