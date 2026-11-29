"""Aislamiento de Writing (ADR-0028), exigido por el inventario de rutas con identificador.

Un documento solo existe para su propietario: otro usuario recibe 404 en todas las rutas, no
puede pedir asistencia sobre él (el modelo no se llama) y el documento sigue intacto. Un documento
tampoco puede ir a un proyecto ajeno, ni por la API ni directamente en la base.
"""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, FakeProvider

pytestmark = pytest.mark.security
Factory = Callable[..., TestClient]


def _document(client: TestClient) -> str:
    response = client.post(
        "/api/writing", json={"title": "Carta", "content": "Texto privado de A"}, headers=HEADERS
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_writing_documents_of_another_user_do_not_exist(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner = logged_in("owner@example.com")
    document = _document(owner)
    outsider = logged_in("outsider@example.com")
    item = f"/api/writing/{document}"
    calls = len(provider.requests)

    assert outsider.get(item).status_code == 404
    assert outsider.patch(item, json={"content": "robado"}, headers=HEADERS).status_code == 404
    assert outsider.delete(item, headers=HEADERS).status_code == 404
    assert outsider.get(f"{item}/versions").status_code == 404
    assert outsider.post(f"{item}/versions/1/restore", headers=HEADERS).status_code == 404
    assisted = outsider.post(
        f"{item}/assist", json={"action": "improve", "text": "x"}, headers=HEADERS
    )
    assert assisted.status_code == 404
    assert len(provider.requests) == calls, "no se llama al modelo por un documento ajeno"
    assert outsider.get("/api/writing").json() == {"documents": []}

    intact = owner.get(item).json()
    assert intact["content"] == "Texto privado de A"


def test_writing_documents_cannot_go_into_another_users_project(
    logged_in: Factory, database: Database
) -> None:
    owner = logged_in("owner@example.com")
    project = owner.post("/api/projects", json={"name": "Privado"}, headers=HEADERS).json()["id"]
    outsider = logged_in("outsider@example.com")
    refused = outsider.post(
        "/api/writing", json={"title": "x", "project_id": project}, headers=HEADERS
    )
    assert refused.status_code == 404
    mine = _document(outsider)
    patched = outsider.patch(f"/api/writing/{mine}", json={"project_id": project}, headers=HEADERS)
    assert patched.status_code == 404
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError, match="propietario"):
        db.execute("UPDATE writing_documents SET project_id = ? WHERE id = ?", (project, mine))
