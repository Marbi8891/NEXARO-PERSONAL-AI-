"""Learning Hub (ADR-0032): el progreso y las notas de un usuario no son visibles ni editables
por otro, ni por la API ni por la base (sin usuario no hay fila)."""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

Factory = Callable[..., TestClient]
URL = "/api/learning/courses/python-fundamentos/lessons/py-02"


def test_progress_and_notes_are_per_user(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    ana.put(f"{URL}/progress", json={"status": "in_progress", "notes": "privado"}, headers=HEADERS)

    seen_by_bea = bea.get(URL).json()["progress"]
    assert seen_by_bea == {
        "status": "not_started", "notes": "", "completed_at": None, "updated_at": None
    }  # fmt: skip
    assert bea.get("/api/learning/continue").json()["lesson"] is None
    courses = bea.get("/api/learning/courses").json()["courses"]
    assert all(lesson["status"] == "not_started" for c in courses for lesson in c["lessons"])

    # Lo que escribe Bea es suyo y no pisa lo de Ana.
    bea.put(f"{URL}/progress", json={"status": "completed", "notes": "mío"}, headers=HEADERS)
    assert ana.get(URL).json()["progress"]["notes"] == "privado"
    assert ana.get(URL).json()["progress"]["status"] == "in_progress"


def test_progress_needs_an_existing_user(logged_in: Factory, database: Database) -> None:
    logged_in("ana@example.com")  # crea la app: migraciones aplicadas
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO learning_progress (user_id, course_id, lesson_id, status)"
            " VALUES ('nadie', 'python-fundamentos', 'py-01', 'completed')"
        )
