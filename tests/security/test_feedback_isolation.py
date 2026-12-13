"""Aislamiento de la valoración de respuestas (ADR-0057): nadie valora ni ve valoraciones ajenas y
el informe agregado es solo para administradores y no contiene contenido ni usuarios."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, FakeProvider
from tests.integration.test_message_feedback import ask

pytestmark = pytest.mark.security


def test_cannot_rate_foreign_user_or_missing_messages_and_404_is_indistinguishable(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    owner = logged_in("a@example.com")
    other = logged_in("b@example.com")
    conversation_id, message_id = ask(owner)
    with database.connect() as db:
        user_message_id = db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user'",
            (conversation_id,),
        ).fetchone()["id"]

    responses = [
        other.put(f"/api/messages/{message_id}/feedback", json={"rating": "up"}, headers=HEADERS),
        owner.put(
            f"/api/messages/{user_message_id}/feedback", json={"rating": "up"}, headers=HEADERS
        ),
        owner.put("/api/messages/999999/feedback", json={"rating": "up"}, headers=HEADERS),
        other.delete(f"/api/messages/{message_id}/feedback", headers=HEADERS),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404, 404]
    assert len({r.text for r in responses}) == 1
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM message_feedback").fetchone()["n"] == 0


def test_quality_report_is_admin_only_and_has_no_content_or_users(
    logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    provider.content = "respuesta secreta"
    user = logged_in("a@example.com")
    admin = logged_in("admin@example.com", role="admin")
    _, first = ask(user, "pregunta privada")
    _, second = ask(user, "otra")
    user.put(f"/api/messages/{first}/feedback", json={"rating": "up"}, headers=HEADERS)
    user.put(
        f"/api/messages/{second}/feedback",
        json={"rating": "down", "reason": "incorrect"},
        headers=HEADERS,
    )

    assert user.get("/api/admin/intelligence/feedback").status_code == 403
    response = admin.get("/api/admin/intelligence/feedback?days=7")
    assert response.status_code == 200
    report = response.json()
    assert report["days"] == 7
    [group] = report["groups"]
    assert (group["up"], group["down"], group["total"]) == (1, 1, 2)
    assert group["approval_rate"] == 0.5
    assert group["enough_data"] is False  # 2 valoraciones no son una conclusión
    assert group["reasons"] == {"incorrect": 1}
    text = response.text
    for leaked in ("respuesta secreta", "pregunta privada", "a@example.com"):
        assert leaked not in text
