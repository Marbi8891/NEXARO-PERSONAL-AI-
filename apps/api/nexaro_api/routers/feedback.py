"""NEXARO Intelligence, fase 1 (ADR-0052): valorar respuestas y ver la calidad por modelo.

- Valorar o quitar la valoración: solo con sesión (no con claves de API) y solo respuestas del
  asistente de conversaciones propias. Ajena, de usuario o inexistente: 404 sin distinguir.
- Informe agregado: solo administradores. Números por modelo y agente; nunca contenido ni quién
  valoró.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response

from nexaro_api.deps import AdminUser, Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import MessageFeedbackRequest
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.personal_ai import feedback as store
from products.personal_ai.feedback import FeedbackNotFoundError, FeedbackValidationError

router = APIRouter(prefix="/api", tags=["intelligence"])

NOT_FOUND = HTTPException(status_code=404, detail="Respuesta no encontrada")


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: int) -> None:
    """Solo el hecho y el mensaje: ni la valoración ni el motivo (son opinión del usuario)."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="message",
            target_id=str(target),
            ip=client_ip(request),
        )


@router.put("/messages/{message_id}/feedback")
def put_feedback(
    message_id: int,
    body: MessageFeedbackRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            saved = store.set_feedback(db, user["id"], message_id, body.rating, body.reason)
    except FeedbackNotFoundError:
        raise NOT_FOUND from None
    except FeedbackValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "message.feedback", message_id)
    return {"feedback": saved}


@router.delete("/messages/{message_id}/feedback", status_code=204)
def delete_feedback(message_id: int, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            store.clear_feedback(db, user["id"], message_id)
    except FeedbackNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "message.feedback_clear", message_id)
    return Response(status_code=204)


@router.get("/admin/intelligence/feedback")
def feedback_report(
    admin: AdminUser,
    ctx: Ctx,
    days: int = Query(default=30, ge=1, le=store.MAX_WINDOW_DAYS),
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return store.quality_report(db, days)
