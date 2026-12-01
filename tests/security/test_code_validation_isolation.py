"""Code Validation (ADR-0041): una validación ajena no existe (404) en ninguna ruta, no se puede
asociar a una conversación ajena y se borra con su usuario y con su conversación."""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.conftest import HEADERS

pytestmark = pytest.mark.security

Factory = Callable[..., TestClient]
CODE = "```python\ndef doble(x: int) -> int:\n    return x * 2\n```"


def _job(database: Database, email: str, conversation_id: str | None = None) -> str:
    """Fila creada directamente: el aislamiento no depende de que la tarea en segundo plano
    termine (TestClient sin contexto cierra su bucle tras cada petición)."""
    job_id = str(uuid.uuid4())
    with database.connect() as db:
        user_id = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0]
        db.execute(
            "INSERT INTO code_validations (id, user_id, conversation_id, status, logs) "
            "VALUES (?, ?, ?, 'FAILED', 'secreto de ana')",
            (job_id, user_id, conversation_id),
        )
    return job_id


def test_foreign_validation_is_404_everywhere(logged_in: Factory, database: Database) -> None:
    logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    job_id = _job(database, "ana@example.com")
    for path in (f"/api/code/validation/{job_id}", f"/api/code/validation/{job_id}/logs"):
        response = bea.get(path)
        assert response.status_code == 404, path
        assert "secreto" not in response.text


def test_cannot_attach_a_validation_to_a_foreign_conversation(
    logged_in: Factory, database: Database
) -> None:
    logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    conversation_id = str(uuid.uuid4())
    with database.connect() as db:
        ana_id = db.execute("SELECT id FROM users WHERE email = 'ana@example.com'").fetchone()[0]
        db.execute(
            "INSERT INTO conversations (id, user_id) VALUES (?, ?)", (conversation_id, ana_id)
        )
    response = bea.post(
        "/api/code/validate",
        json={"answer": CODE, "conversation_id": conversation_id, "self_correct": False},
        headers=HEADERS,
    )
    assert response.status_code == 404
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM code_validations").fetchone()[0] == 0


def test_validations_are_deleted_with_their_conversation(
    logged_in: Factory, database: Database, settings: Settings
) -> None:
    ana = logged_in("ana@example.com")
    conversation_id = str(uuid.uuid4())
    with database.connect() as db:
        ana_id = db.execute("SELECT id FROM users WHERE email = 'ana@example.com'").fetchone()[0]
        db.execute(
            "INSERT INTO conversations (id, user_id) VALUES (?, ?)", (conversation_id, ana_id)
        )
    job_id = _job(database, "ana@example.com", conversation_id)
    assert ana.delete(f"/api/conversations/{conversation_id}", headers=HEADERS).status_code in (
        200,
        204,
    )
    with database.connect() as db:
        gone = db.execute("SELECT 1 FROM code_validations WHERE id = ?", (job_id,)).fetchone()
    assert gone is None



def test_foreign_user_cannot_delete_validation(
    logged_in: Factory, database: Database
) -> None:
    logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    job_id = _job(database, "ana@example.com")
    response = bea.delete(f"/api/code/validation/{job_id}", headers=HEADERS)
    assert response.status_code == 404
    with database.connect() as db:
        assert db.execute(
            "SELECT 1 FROM code_validations WHERE id = ?", (job_id,)
        ).fetchone() is not None
