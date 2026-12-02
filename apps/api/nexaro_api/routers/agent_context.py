"""API autenticada para contexto persistente por proyecto."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_core.audit import record_event
from products.agent_runtime.context import ContextKind, context_public, get_context, put_context

router = APIRouter(prefix="/api/agent-context", tags=["agent-runtime"])


class ContextWriteRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=120)
    kind: Literal[
        "objective", "specification", "requirement", "architecture_decision",
        "execution_state", "pending_task", "previous_result",
    ]
    key: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=16_000)
    source: str = Field(default="user", min_length=1, max_length=80)


@router.post("", status_code=201)
def write_context(
    body: ContextWriteRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            item = put_context(
                db, user["id"], body.project_id, ContextKind(body.kind),
                body.key, body.content, body.source,
            )
            record_event(
                db, "agent.context.write", "success", actor_user_id=user["id"],
                target_type="agent_project_context", target_id=item.id,
                ip=client_ip(request), details={"kind": item.kind.value, "source": item.source},
            )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return context_public(item)


@router.get("")
def read_context(
    project_id: str, user: CurrentUser, ctx: Ctx, kind: ContextKind | None = None
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        items = get_context(db, user["id"], project_id, kind)
    return {
        "project_id": project_id,
        "items": [context_public(item) for item in items],
        "content_trust": "untrusted",
    }
