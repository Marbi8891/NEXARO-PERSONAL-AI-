"""Aislamiento de los proyectos (ADR-0027) que exige el inventario de rutas con identificador.

Un proyecto solo existe para su propietario: otro usuario recibe 404 al leerlo, cambiarlo,
borrarlo, meter conversaciones en él o empezar un chat dentro, y el proyecto sigue intacto. La
base de datos impone además que una conversación solo entre en un proyecto de su mismo dueño.
"""

import json
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

pytestmark = pytest.mark.security
Factory = Callable[..., TestClient]


def _project(client: TestClient, name: str = "Tesis") -> str:
    response = client.post(
        "/api/projects", json={"name": name, "instructions": "secreto de A"}, headers=HEADERS
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _conversation(client: TestClient, project_id: str | None = None) -> str:
    body: dict[str, Any] = {"message": "hola"}
    if project_id:
        body["project_id"] = project_id
    response = client.post("/api/chat/stream", json=body, headers=HEADERS)
    assert response.status_code == 200, response.text
    first = response.text.split("\n\n")[0]
    return str(json.loads(first[6:])["conversation_id"])


def test_projects_of_another_user_do_not_exist(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com")
    project = _project(owner)
    conversation_a = _conversation(owner, project)
    outsider = logged_in("outsider@example.com")
    conversation_b = _conversation(outsider)
    item = f"/api/projects/{project}"

    assert outsider.get(item).status_code == 404
    assert outsider.patch(item, json={"name": "robado"}, headers=HEADERS).status_code == 404
    assert outsider.delete(item, headers=HEADERS).status_code == 404
    assert outsider.get("/api/projects").json() == {"projects": []}
    # Ni meter su conversación en el proyecto ajeno, ni tocar la conversación ajena.
    move = {"project_id": project}
    assert (
        outsider.put(
            f"/api/conversations/{conversation_b}/project", json=move, headers=HEADERS
        ).status_code
        == 404
    )
    own = _project(outsider, "Mío")
    assert (
        outsider.put(
            f"/api/conversations/{conversation_a}/project",
            json={"project_id": own},
            headers=HEADERS,
        ).status_code
        == 404
    )
    assert (
        outsider.put(
            f"/api/conversations/{conversation_a}/project",
            json={"project_id": None},
            headers=HEADERS,
        ).status_code
        == 404
    )
    # Ni empezar un chat dentro: 404 y no se crea nada.
    started = outsider.post(
        "/api/chat/stream", json={"message": "hola", "project_id": project}, headers=HEADERS
    )
    assert started.status_code == 404
    assert (
        outsider.post(
            "/api/chat", json={"message": "hola", "project_id": project}, headers=HEADERS
        ).status_code
        == 404
    )

    intact = owner.get(item).json()
    assert intact["name"] == "Tesis"
    assert intact["instructions"] == "secreto de A"
    assert [c["id"] for c in intact["conversations"]] == [conversation_a]


def test_database_refuses_a_project_of_another_owner(
    logged_in: Factory, database: Database
) -> None:
    owner = logged_in("owner@example.com")
    project = _project(owner)
    outsider = logged_in("outsider@example.com")
    conversation_b = _conversation(outsider)
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError, match="propietario"):
        db.execute(
            "UPDATE conversations SET project_id = ? WHERE id = ?", (project, conversation_b)
        )
