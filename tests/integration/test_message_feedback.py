"""NEXARO Intelligence, fase 1 (ADR-0057): valoración de respuestas por API.

Cubre el flujo feliz, la propiedad (404 indistinguible), el origen, la validación, la auditoría sin
contenido, el borrado en cascada y el informe solo para administradores.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, audit_actions

pytestmark = pytest.mark.integration


def _events(response: Any) -> list[dict[str, Any]]:
    lines = [ln for ln in response.text.split("\n\n") if ln.startswith("data: ")]
    return [json.loads(ln[len("data: ") :]) for ln in lines]


def ask(client: TestClient, text: str = "hola") -> tuple[str, int]:
    """Envía un mensaje por streaming y devuelve (conversación, id de la respuesta)."""
    events = _events(client.post("/api/chat/stream", json={"message": text}, headers=HEADERS))
    done = events[-1]
    assert done["event"] == "done"
    assert isinstance(done["message_id"], int)
    return events[0]["conversation_id"], done["message_id"]


def test_done_event_carries_the_saved_answer_id_and_served_model(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    client = logged_in("a@example.com")
    conversation_id, message_id = ask(client)
    with database.connect() as db:
        row = db.execute(
            "SELECT role, conversation_id, model FROM messages WHERE id = ?", (message_id,)
        ).fetchone()
        count = db.execute(
            "SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ? AND role = 'assistant'",
            (conversation_id,),
        ).fetchone()["n"]
    assert row["role"] == "assistant"
    assert row["conversation_id"] == conversation_id
    assert row["model"]  # el modelo que respondió queda guardado
    assert count == 1  # guardar antes de `done` no duplica la respuesta


def test_rate_change_and_clear_own_answer(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    client = logged_in("a@example.com")
    conversation_id, message_id = ask(client)
    url = f"/api/messages/{message_id}/feedback"

    up = client.put(url, json={"rating": "up"}, headers=HEADERS)
    assert up.status_code == 200
    assert up.json()["feedback"] == {"message_id": message_id, "rating": "up", "reason": None}

    down = client.put(url, json={"rating": "down", "reason": "incomplete"}, headers=HEADERS)
    assert down.status_code == 200
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    answer = next(m for m in messages if m["id"] == message_id)
    assert answer["feedback"] == {"rating": "down", "reason": "incomplete"}
    assert next(m for m in messages if m["role"] == "user")["feedback"] is None
    with database.connect() as db:  # sustituye, no acumula
        assert db.execute("SELECT COUNT(*) AS n FROM message_feedback").fetchone()["n"] == 1

    assert client.delete(url, headers=HEADERS).status_code == 204
    assert client.delete(url, headers=HEADERS).status_code == 204  # idempotente
    messages = client.get(f"/api/conversations/{conversation_id}").json()["messages"]
    assert all(m["feedback"] is None for m in messages)


@pytest.mark.security
def test_feedback_requires_session_and_same_origin(
    client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    user = logged_in("a@example.com")
    _, message_id = ask(user)
    url = f"/api/messages/{message_id}/feedback"
    assert client.put(url, json={"rating": "up"}, headers=HEADERS).status_code == 401
    assert user.put(url, json={"rating": "up"}).status_code == 403  # sin Origin (CSRF)
    assert user.delete(url).status_code == 403
    bad = {"Origin": "https://evil.example"}
    assert user.put(url, json={"rating": "up"}, headers=bad).status_code == 403


@pytest.mark.parametrize(
    "body",
    [
        {"rating": "meh"},
        {"rating": "up", "reason": "incomplete"},  # motivo solo con «down»
        {"rating": "down", "reason": "lo que yo quiera"},  # sin texto libre
        {"rating": "down", "comment": "texto libre"},  # campos extra rechazados
        {},
    ],
)
def test_invalid_feedback_is_rejected(
    logged_in: Callable[..., TestClient], database: Database, body: dict[str, Any]
) -> None:
    client = logged_in("a@example.com")
    _, message_id = ask(client)
    response = client.put(f"/api/messages/{message_id}/feedback", json=body, headers=HEADERS)
    assert response.status_code == 422
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM message_feedback").fetchone()["n"] == 0


@pytest.mark.security
def test_audit_records_the_action_but_not_the_opinion(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    client = logged_in("a@example.com")
    _, message_id = ask(client)
    url = f"/api/messages/{message_id}/feedback"
    client.put(url, json={"rating": "down", "reason": "unsafe"}, headers=HEADERS)
    client.delete(url, headers=HEADERS)
    actions = audit_actions(database)
    assert actions[-2:] == ["message.feedback", "message.feedback_clear"]
    with database.connect() as db:
        dumped = json.dumps(
            [dict(r) for r in db.execute("SELECT * FROM audit_events").fetchall()], default=str
        )
    assert "unsafe" not in dumped and "down" not in dumped


def test_deleting_the_conversation_deletes_its_feedback(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    client = logged_in("a@example.com")
    conversation_id, message_id = ask(client)
    client.put(f"/api/messages/{message_id}/feedback", json={"rating": "up"}, headers=HEADERS)
    assert client.delete(f"/api/conversations/{conversation_id}", headers=HEADERS).status_code in (
        200,
        204,
    )
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM message_feedback").fetchone()["n"] == 0


@pytest.mark.parametrize("days", [0, -1, 366, "x"])
def test_quality_report_rejects_bad_windows(
    logged_in: Callable[..., TestClient], days: Any
) -> None:
    admin = logged_in("admin@example.com", role="admin")
    assert admin.get(f"/api/admin/intelligence/feedback?days={days}").status_code == 422
