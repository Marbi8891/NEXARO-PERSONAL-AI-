"""Espacio «Personal» del administrador (ADR-0035): organización propia creada bajo demanda para
usar las funciones de equipo. Solo administradores; idempotente; sin acceso a datos ajenos."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS, audit_actions

Factory = Callable[..., TestClient]
URL = "/api/organizations/personal"


def test_only_admins_with_valid_origin(client: TestClient, logged_in: Factory) -> None:
    assert client.post(URL, headers=HEADERS).status_code == 401
    assert logged_in("user@example.com").post(URL, headers=HEADERS).status_code == 403
    admin = logged_in("admin@example.com", role="admin")
    assert admin.post(URL, headers={"Origin": "https://evil.example"}).status_code == 403


def test_creates_once_and_unlocks_team_features(logged_in: Factory, database: Database) -> None:
    admin = logged_in("admin@example.com", role="admin")
    assert admin.get("/api/organizations").json()["organizations"] == []
    first = admin.post(URL, headers=HEADERS).json()
    again = admin.post(URL, headers=HEADERS).json()
    assert first["created"] is True and again["created"] is False
    org = first["organization"]
    assert again["organization"]["id"] == org["id"]
    assert (org["name"], org["role"]) == ("Personal", "owner")
    assert [o["id"] for o in admin.get("/api/organizations").json()["organizations"]] == [org["id"]]
    assert audit_actions(database).count("org.create") == 1

    # Lo que antes exigía crear una organización a mano ya funciona en el espacio Personal.
    prompts = f"/api/organizations/{org['id']}/prompts"
    installed = admin.post(
        f"{prompts}/install",
        json={"catalogue_id": "catalog-012-code-reviewer"},
        headers=HEADERS,
    )
    assert installed.status_code == 201
    assert admin.get(prompts).json()["total"] == 1
    assert admin.get(f"/api/organizations/{org['id']}/documents").status_code == 200
    assert admin.get(f"/api/organizations/{org['id']}/expenses").status_code == 200


def test_personal_spaces_are_separate_per_admin(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com", role="admin")
    bea = logged_in("bea@example.com", role="admin")
    ana_org = ana.post(URL, headers=HEADERS).json()["organization"]["id"]
    bea_org = bea.post(URL, headers=HEADERS).json()["organization"]["id"]
    assert ana_org != bea_org
    assert bea.get(f"/api/organizations/{ana_org}/prompts").status_code in (403, 404)
