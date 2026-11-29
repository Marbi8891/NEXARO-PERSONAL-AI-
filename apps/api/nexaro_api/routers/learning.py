"""Learning Hub (ADR-0032): currículo propio y progreso personal.

El currículo es el mismo para todos; el progreso y las notas son de cada usuario y solo se leen
y escriben con el usuario de la sesión. No se registra el contenido de las notas.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, validate_origin
from nexaro_core.database import begin_write
from products.learning import service
from products.learning.service import LessonNotFoundError, Status

router = APIRouter(prefix="/api/learning", tags=["learning"])

NOT_FOUND = HTTPException(status_code=404, detail="Lección no encontrada")


class ProgressRequest(BaseModel):
    status: Status
    notes: str = Field(default="", max_length=service.NOTES_MAX)


@router.get("/courses")
def list_courses(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"courses": service.list_courses(db, user["id"])}


@router.get("/courses/{course_id}/lessons/{lesson_id}")
def get_lesson(course_id: str, lesson_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return service.get_lesson(db, user["id"], course_id, lesson_id)
    except LessonNotFoundError:
        raise NOT_FOUND from None


@router.put("/courses/{course_id}/lessons/{lesson_id}/progress")
def save_progress(
    request: Request,
    course_id: str,
    lesson_id: str,
    body: ProgressRequest,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return service.save_progress(
                db, user["id"], course_id, lesson_id, body.status, body.notes
            )
    except LessonNotFoundError:
        raise NOT_FOUND from None


@router.get("/continue")
def continue_learning(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"lesson": service.continue_lesson(db, user["id"])}
