"""Encargos de la Fábrica ligados a una organización (ADR-EAP-004 §7, migración 0037).

La organización es opcional y de contexto: quién ve el encargo lo sigue decidiendo su
propietario. Al crear se usa la única organización activa del usuario; con varias o ninguna queda
vacía. Solo se asigna una organización a la que el usuario pertenece (404 si no), y el esquema lo
garantiza aunque se escriba directamente en la base.
"""

import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api.bootstrap import all_migrations
from nexaro_core.database import Database, run_migrations
from nexaro_core.identity import create_user
from nexaro_core.organizations.service import create_organization
from tests.conftest import HEADERS, PASSWORD

Factory = Callable[..., TestClient]
BASE = "/api/factory/engagements"


def _user_id(database: Database, email: str) -> str:
    with database.connect() as db:
        return str(db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()[0])


def _organization(database: Database, owner_id: str, slug: str) -> str:
    with database.connect() as db:
        return str(create_organization(db, slug, slug, owner_id)["id"])


def _create(client: TestClient, **body: Any) -> Any:
    data = {"client_name": "Peluquería Ana", "title": "Web de reservas", **body}
    return client.post(BASE, json=data, headers=HEADERS)


def test_without_organizations_it_stays_empty(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    engagement = _create(ana).json()
    assert engagement["organization_id"] is None


def test_single_active_organization_is_used_by_default(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    org = _organization(database, _user_id(database, "ana@example.com"), "personal-ana")
    engagement = _create(ana).json()
    assert engagement["organization_id"] == org
    listed = ana.get(BASE).json()["engagements"]
    assert listed[0]["organization_id"] == org


def test_with_several_organizations_nothing_is_guessed(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    ana_id = _user_id(database, "ana@example.com")
    first = _organization(database, ana_id, "uno")
    _organization(database, ana_id, "dos")
    assert _create(ana).json()["organization_id"] is None
    explicit = _create(ana, organization_id=first).json()
    assert explicit["organization_id"] == first


def test_suspended_organization_is_not_a_default(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    org = _organization(database, _user_id(database, "ana@example.com"), "parada")
    with database.connect() as db:
        db.execute("UPDATE organizations SET status = 'suspended' WHERE id = ?", (org,))
    assert _create(ana).json()["organization_id"] is None
    assert _create(ana, organization_id=org).status_code == 404


def test_foreign_organization_is_404_on_create_and_update(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    logged_in("bea@example.com")
    foreign = _organization(database, _user_id(database, "bea@example.com"), "de-bea")
    response = _create(ana, organization_id=foreign)
    assert response.status_code == 404
    assert response.json()["detail"] == "Organización no encontrada"
    assert _create(ana, organization_id=str(uuid.uuid4())).status_code == 404

    engagement = _create(ana).json()
    path = f"{BASE}/{engagement['id']}"
    assert ana.patch(path, json={"organization_id": foreign}, headers=HEADERS).status_code == 404
    assert ana.get(path).json()["organization_id"] is None


def test_update_assigns_and_detaches(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    engagement = _create(ana).json()
    org = _organization(database, _user_id(database, "ana@example.com"), "personal-ana")
    path = f"{BASE}/{engagement['id']}"
    updated = ana.patch(path, json={"organization_id": org}, headers=HEADERS).json()
    assert updated["organization_id"] == org
    # Cambiar otro campo no toca la organización.
    assert ana.patch(path, json={"title": "Otro"}, headers=HEADERS).json()["organization_id"] == org
    detached = ana.patch(path, json={"organization_id": None}, headers=HEADERS).json()
    assert detached["organization_id"] is None


def test_organization_does_not_grant_access_to_other_members(
    logged_in: Factory, database: Database
) -> None:
    """Compartir organización no comparte encargos: siguen siendo de su propietario."""
    ana = logged_in("ana@example.com")
    bea = logged_in("bea@example.com")
    org = _organization(database, _user_id(database, "ana@example.com"), "equipo")
    with database.connect() as db:
        db.execute(
            "INSERT INTO memberships (id, organization_id, user_id, role_id) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), org, _user_id(database, "bea@example.com"), "member"),
        )
    engagement = _create(ana, organization_id=org).json()
    assert bea.get(f"{BASE}/{engagement['id']}").status_code == 404
    assert bea.get(BASE).json()["engagements"] == []


def test_schema_rejects_an_organization_of_which_the_owner_is_not_member(
    logged_in: Factory, database: Database
) -> None:
    logged_in("ana@example.com")
    logged_in("bea@example.com")
    ana_id = _user_id(database, "ana@example.com")
    foreign = _organization(database, _user_id(database, "bea@example.com"), "de-bea")
    own = _organization(database, ana_id, "de-ana")
    with database.connect() as db:
        with pytest.raises(sqlite3.IntegrityError, match="no pertenece"):
            db.execute(
                "INSERT INTO factory_engagements (id, owner_user_id, organization_id, client_name,"
                " title, vat_bp) VALUES ('x', ?, ?, 'C', 'T', 2100)",
                (ana_id, foreign),
            )
        db.execute(
            "INSERT INTO factory_engagements (id, owner_user_id, organization_id, client_name,"
            " title, vat_bp) VALUES ('y', ?, ?, 'C', 'T', 2100)",
            (ana_id, own),
        )
        with pytest.raises(sqlite3.IntegrityError, match="no pertenece"):
            db.execute(
                "UPDATE factory_engagements SET organization_id = ? WHERE id = 'y'", (foreign,)
            )


def test_deleting_the_organization_keeps_the_engagement(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    org = _organization(database, _user_id(database, "ana@example.com"), "temporal")
    engagement = _create(ana).json()
    with database.connect() as db:
        db.execute("PRAGMA foreign_keys = ON")
        for table in ("subscriptions", "memberships"):
            db.execute(f"DELETE FROM {table} WHERE organization_id = ?", (org,))  # noqa: S608
        db.execute("DELETE FROM organizations WHERE id = ?", (org,))
    assert ana.get(f"{BASE}/{engagement['id']}").json()["organization_id"] is None


def test_migration_backfills_only_unambiguous_owners(tmp_path: Path) -> None:
    """Base en 0036 con tres propietarios: sin organización, con una y con dos."""
    migrations = all_migrations()
    before = next(
        i for i, m in enumerate(migrations) if m.name == "factory_engagement_organization"
    )
    database = Database(tmp_path / "nexaro.db")
    run_migrations(database, migrations[:before])
    with database.connect() as db:
        users = {
            name: create_user(db, f"{name}@example.com", PASSWORD, approved=True)
            for name in ("sin", "una", "dos")
        }
        single = create_organization(db, "Personal", "personal-una", users["una"])["id"]
        create_organization(db, "A", "dos-a", users["dos"])
        create_organization(db, "B", "dos-b", users["dos"])
        for name, user_id in users.items():
            db.execute(
                "INSERT INTO factory_engagements (id, owner_user_id, client_name, title, vat_bp)"
                " VALUES (?, ?, 'C', 'T', 2100)",
                (name, user_id),
            )
    run_migrations(database, migrations)
    with database.connect() as db:
        rows = dict(db.execute("SELECT id, organization_id FROM factory_engagements").fetchall())
    assert rows == {"sin": None, "una": single, "dos": None}
