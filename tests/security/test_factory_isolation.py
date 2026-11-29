"""Fábrica (ADR-0036): un encargo ajeno no existe (404) en ninguna ruta, y el esquema impide
ligar un proyecto o una propuesta de otro usuario."""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

Factory = Callable[..., TestClient]
BASE = "/api/factory/engagements"


def test_foreign_engagement_is_404_everywhere(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    engagement = ana.post(
        BASE, json={"client_name": "C", "title": "T", "brief": "b"}, headers=HEADERS
    ).json()
    path = f"{BASE}/{engagement['id']}"
    calls = [
        ("GET", path, None),
        ("PATCH", path, {"title": "robado"}),
        ("DELETE", path, None),
        ("PUT", f"{path}/requirements", {"items": []}),
        ("PUT", f"{path}/work-items", {"items": []}),
        ("POST", f"{path}/requirements/suggest", {}),
        ("POST", f"{path}/work-items/suggest", {}),
        ("POST", f"{path}/proposal", None),
    ]
    for method, url, body in calls:
        response = bea.request(method, url, json=body, headers=HEADERS)
        assert response.status_code == 404, (method, url, response.status_code)
    assert bea.get(BASE).json()["engagements"] == []
    assert ana.get(path).json()["title"] == "T"


def test_foreign_project_is_rejected(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    project = bea.post("/api/projects", json={"name": "Privado"}, headers=HEADERS).json()["id"]
    response = ana.post(
        BASE, json={"client_name": "C", "title": "T", "project_id": project}, headers=HEADERS
    )
    assert response.status_code == 404
    with database.connect() as db:
        ana_id = db.execute("SELECT id FROM users WHERE email = 'ana@example.com'").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError, match="mismo propietario"):
            db.execute(
                "INSERT INTO factory_engagements (id, owner_user_id, project_id, client_name,"
                " title, vat_bp) VALUES ('x', ?, ?, 'C', 'T', 2100)",
                (ana_id, project),
            )
