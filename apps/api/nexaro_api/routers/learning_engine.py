"""API de feedback y administración de NEXARO Learning Engine."""
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from ai_gateway.learning import LearningStore
from nexaro_api.deps import AdminUser, Ctx, CurrentUser, validate_origin

feedback_router = APIRouter(prefix="/api/learning", tags=["learning-engine"])
admin_router = APIRouter(prefix="/api/admin/learning", tags=["learning-engine"])


class FeedbackRequest(BaseModel):
    decision_id: str = Field(min_length=36, max_length=36)
    rating: int = Field(ge=1, le=5)


@feedback_router.post("/feedback")
def submit_feedback(body: FeedbackRequest, request: Request, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    accepted = LearningStore(ctx.database).feedback(
        decision_id=body.decision_id, user_id=user["id"], rating=body.rating
    )
    if not accepted:
        raise HTTPException(status_code=404, detail="Decisión no encontrada o ya valorada")
    return {"accepted": True}


@admin_router.get("")
def learning_status(admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    return LearningStore(ctx.database).status()


@admin_router.post("/train")
def train_learning_policy(request: Request, admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    return LearningStore(ctx.database).train()


@admin_router.post("/publish")
def publish_learning_policy(request: Request, admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        return LearningStore(ctx.database).publish()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@admin_router.post("/disable")
def disable_learning_policy(request: Request, admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    return LearningStore(ctx.database).disable()
