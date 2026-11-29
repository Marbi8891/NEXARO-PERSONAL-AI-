"""Learning Hub (ADR-0032): lectura del currículo y progreso por usuario.

El currículo está en memoria (content.py); el progreso se lee con UNA consulta por petición y se
cruza en Python, sin consultas por curso ni por lección. Todo filtra por `user_id`: el progreso
de otro usuario nunca se lee ni se escribe.
"""

import sqlite3
from typing import Any, Literal

from products.learning.content import COURSES

Status = Literal["not_started", "in_progress", "completed"]
STATUSES: tuple[Status, ...] = ("not_started", "in_progress", "completed")
NOTES_MAX = 3000


class LessonNotFoundError(LookupError):
    pass


_COURSES = {c["id"]: c for c in COURSES}
_LESSONS = {(c["id"], lesson["id"]): lesson for c in COURSES for lesson in c["lessons"]}


def _lesson(course_id: str, lesson_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    lesson = _LESSONS.get((course_id, lesson_id))
    if lesson is None:
        raise LessonNotFoundError(lesson_id)
    return _COURSES[course_id], lesson


def _progress(db: sqlite3.Connection, user_id: str) -> dict[tuple[str, str], dict[str, Any]]:
    rows = db.execute(
        "SELECT course_id, lesson_id, status, notes, completed_at, updated_at"
        " FROM learning_progress WHERE user_id = ?",
        (user_id,),
    ).fetchall()
    return {(r["course_id"], r["lesson_id"]): dict(r) for r in rows}


def list_courses(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    progress = _progress(db, user_id)
    result = []
    for course in COURSES:
        lessons = [
            {
                "id": lesson["id"],
                "title": lesson["title"],
                "order": lesson["order"],
                "status": progress.get((course["id"], lesson["id"]), {}).get(
                    "status", "not_started"
                ),
            }
            for lesson in sorted(course["lessons"], key=lambda item: item["order"])
        ]
        result.append(
            {
                "id": course["id"],
                "title": course["title"],
                "description": course["description"],
                "category": course["category"],
                "level": course["level"],
                "lessons": lessons,
                "lesson_count": len(lessons),
                "completed_count": sum(item["status"] == "completed" for item in lessons),
            }
        )
    return result


def get_lesson(
    db: sqlite3.Connection, user_id: str, course_id: str, lesson_id: str
) -> dict[str, Any]:
    course, lesson = _lesson(course_id, lesson_id)
    row = db.execute(
        "SELECT status, notes, completed_at, updated_at FROM learning_progress"
        " WHERE user_id = ? AND course_id = ? AND lesson_id = ?",
        (user_id, course_id, lesson_id),
    ).fetchone()
    progress = (
        dict(row)
        if row
        else {"status": "not_started", "notes": "", "completed_at": None, "updated_at": None}
    )
    return {
        "course_id": course_id,
        "course_title": course["title"],
        "id": lesson["id"],
        "title": lesson["title"],
        "order": lesson["order"],
        "content": lesson["content"],
        "exercise": lesson["exercise"],
        "progress": progress,
    }


def save_progress(
    db: sqlite3.Connection,
    user_id: str,
    course_id: str,
    lesson_id: str,
    status: Status,
    notes: str,
) -> dict[str, Any]:
    _lesson(course_id, lesson_id)
    db.execute(
        """
        INSERT INTO learning_progress (user_id, course_id, lesson_id, status, notes, completed_at,
                                       updated_at)
        VALUES (?, ?, ?, ?, ?, CASE WHEN ? = 'completed' THEN CURRENT_TIMESTAMP END,
                CURRENT_TIMESTAMP)
        ON CONFLICT (user_id, course_id, lesson_id) DO UPDATE SET
            status = excluded.status,
            notes = excluded.notes,
            -- Volver a completar no cambia la fecha de la primera vez.
            completed_at = CASE WHEN excluded.status = 'completed'
                                THEN COALESCE(learning_progress.completed_at, CURRENT_TIMESTAMP)
                           END,
            updated_at = CURRENT_TIMESTAMP
        """,
        (user_id, course_id, lesson_id, status, notes, status),
    )
    progress: dict[str, Any] = get_lesson(db, user_id, course_id, lesson_id)["progress"]
    return progress


def continue_lesson(db: sqlite3.Connection, user_id: str) -> dict[str, Any] | None:
    """La lección en curso tocada más recientemente que siga existiendo en el currículo."""
    rows = db.execute(
        "SELECT course_id, lesson_id, updated_at FROM learning_progress"
        " WHERE user_id = ? AND status = 'in_progress'"
        " ORDER BY updated_at DESC, course_id, lesson_id",
        (user_id,),
    ).fetchall()
    for row in rows:
        found = _LESSONS.get((row["course_id"], row["lesson_id"]))
        if found is not None:
            return {
                "course_id": row["course_id"],
                "course_title": _COURSES[row["course_id"]]["title"],
                "lesson_id": row["lesson_id"],
                "lesson_title": found["title"],
                "updated_at": row["updated_at"],
            }
    return None
