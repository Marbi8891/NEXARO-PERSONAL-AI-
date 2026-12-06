"""Aprobaciones del runtime de agentes (APEX M2): pedir, consultar y decidir.

Solo con sesión de navegador (`CurrentUser`): una clave de API no puede pedir ni decidir. Las
mutaciones validan el `Origin`. Una aprobación ajena responde 404, igual que una inexistente.
No hay ninguna ruta para CONSUMIR una aprobación: la consume el servidor al ejecutar
(`products.agent_runtime.approvals.consume`), nunca el cliente.
"""

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import ApprovalRequest
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime import approvals
from products.agent_runtime.approvals import Operation, Status

router = APIRouter(prefix="/api", tags=["agent-runtime"])


def _view(item: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "id",
        "project_id",
        "tool",
        "operation",
        "params",
        "digest",
        "status",
        "created_at",
        "expires_at",
        "decided_at",
        "used_at",
    )
    return {key: item[key] for key in keys}


def _audit(
    ctx: Ctx, request: Request, user: dict[str, Any], action: str, item: dict[str, Any]
) -> None:
    # Metadatos de la operación, sin los parámetros (pueden contener rutas o contenido).
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="agent_approval",
            target_id=item["id"],
            ip=client_ip(request),
            details={
                "project_id": item["project_id"],
                "tool": item["tool"],
                "operation": item["operation"],
                "digest": item["digest"],
            },
        )


@router.post("/projects/{project_id}/approvals", status_code=201)
def request_approval(
    project_id: str, body: ApprovalRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Pide una aprobación PENDIENTE. No autoriza nada por sí misma."""
    validate_origin(request, ctx)
    op = Operation(user["id"], project_id, body.tool, body.operation, body.params)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            item = approvals.request_approval(db, op, ttl_seconds=body.ttl_seconds)
    except approvals.ApprovalNotFound:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except approvals.ApprovalValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _audit(ctx, request, user, "agent_approval.request", item)
    return _view(item)


@router.get("/approvals")
def list_approvals(
    user: CurrentUser,
    ctx: Ctx,
    status: Annotated[Status | None, Query()] = None,
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        items = approvals.list_approvals(db, user["id"], status=status)
    return {"approvals": [_view(i) for i in items]}


@router.get("/approvals/{approval_id}")
def get_approval(approval_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return _view(approvals.get_approval(db, user["id"], approval_id))
    except approvals.ApprovalNotFound:
        raise HTTPException(status_code=404, detail="Aprobación no encontrada") from None


def _decide(
    approval_id: str, request: Request, user: dict[str, Any], ctx: Ctx, *, approve: bool
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            item = approvals.decide(db, user["id"], approval_id, approve=approve)
    except approvals.ApprovalNotFound:
        raise HTTPException(status_code=404, detail="Aprobación no encontrada") from None
    except approvals.ApprovalStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    _audit(ctx, request, user, f"agent_approval.{'approve' if approve else 'reject'}", item)
    return _view(item)


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    return _decide(approval_id, request, user, ctx, approve=True)


@router.post("/approvals/{approval_id}/reject")
def reject(approval_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    return _decide(approval_id, request, user, ctx, approve=False)
