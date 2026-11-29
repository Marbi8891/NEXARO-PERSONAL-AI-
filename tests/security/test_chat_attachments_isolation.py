"""Aislamiento de los adjuntos del chat (ADR-0030): IDOR y fugas entre usuarios.

Los ids de archivo vienen del cliente y nunca se confía en ellos: se resuelven con el usuario de
la sesión. Un archivo ajeno da el mismo 404 que uno inexistente, no llega al modelo y no deja nada
guardado. Los adjuntos de una conversación ajena tampoco se ven.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, FakeProvider

pytestmark = pytest.mark.security
Factory = Callable[..., TestClient]


def upload(client: TestClient, text: str, name: str) -> str:
    response = client.post(
        "/api/files",
        params={"name": name},
        content=text.encode(),
        headers={**HEADERS, "Content-Type": "text/plain"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_another_users_file_cannot_be_attached(
    logged_in: Factory, provider: FakeProvider, database: Database
) -> None:
    owner = logged_in("owner@example.com")
    private = upload(owner, "nómina de A: 3.000 €", "nomina.txt")
    attacker = logged_in("attacker@example.com", role="admin")
    calls = len(provider.requests)
    for path in ("/api/chat", "/api/chat/stream"):
        response = attacker.post(
            path, json={"message": "dime qué pone", "file_ids": [private]}, headers=HEADERS
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "Archivo adjunto no encontrado"
    mixed = attacker.post(
        "/api/chat",
        json={"message": "x", "file_ids": [upload(attacker, "mío", "mio.txt"), private]},
        headers=HEADERS,
    )
    assert mixed.status_code == 404, "uno ajeno invalida todo el mensaje"
    assert len(provider.requests) == calls, "el contenido nunca llega al modelo"
    assert not any("nómina" in m.content for r in provider.requests for m in r.messages)
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM message_files").fetchone()["n"] == 0


def test_attachments_of_another_users_conversation_are_not_visible(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner = logged_in("owner@example.com")
    file_id = upload(owner, "privado", "privado.txt")
    sent = owner.post("/api/chat", json={"message": "hola", "file_ids": [file_id]}, headers=HEADERS)
    conversation = sent.json()["conversation_id"]
    outsider = logged_in("outsider@example.com")
    assert outsider.get(f"/api/conversations/{conversation}").status_code == 404
    continued = outsider.post(
        "/api/chat", json={"message": "sigue", "conversation_id": conversation}, headers=HEADERS
    )
    assert continued.status_code == 404
    assert outsider.get(f"/api/files/{file_id}/content").status_code == 404
