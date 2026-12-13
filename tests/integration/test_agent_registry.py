"""Registro de agentes (Enterprise M2): versiones inmutables, reglas de rol y autonomía, migración
de agentes existentes, aislamiento entre organizaciones y borrado bloqueado con ejecuciones."""

import json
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
from tests.conftest import HEADERS, PASSWORD
from tests.integration.test_org_agents import add, create, create_org, url

Factory = Callable[..., TestClient]
REGISTRY = next(m.version for m in all_migrations() if m.name == "agent_registry")


def versions(client: TestClient, org: str, agent_id: str) -> list[dict[str, Any]]:
    response = client.get(url(org, f"/{agent_id}/versions"))
    assert response.status_code == 200, response.text
    return list(response.json()["versions"])


def test_new_agent_starts_at_version_one_with_safe_defaults(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent = create(owner, org).json()
    assert agent["version"] == 1 and agent["role"] == "worker"
    assert agent["autonomy_level"] == 2 and agent["capabilities"] == []
    assert agent["execution_limits"]["max_delegation_depth"] == 0
    assert agent["execution_limits"]["max_cost_usd"] == 0.0  # solo modelos locales
    [v1] = versions(owner, org, agent["id"])
    assert v1["version"] == 1 and v1["tools"] == ["documents"]


def test_behaviour_change_creates_version_and_metadata_does_not(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent_id = create(owner, org, instructions="v1").json()["id"]

    renamed = owner.patch(url(org, f"/{agent_id}"), json={"name": "Otro"}, headers=HEADERS)
    assert renamed.json()["version"] == 1  # metadato
    disabled = owner.patch(url(org, f"/{agent_id}"), json={"status": "disabled"}, headers=HEADERS)
    assert disabled.json()["version"] == 1

    changed = owner.patch(
        url(org, f"/{agent_id}"),
        json={"instructions": "v2", "capabilities": ["code.review", "code.review", "docs"]},
        headers=HEADERS,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["version"] == 2
    assert changed.json()["capabilities"] == ["code.review", "docs"]

    same = owner.patch(url(org, f"/{agent_id}"), json={"instructions": "v2"}, headers=HEADERS)
    assert same.json()["version"] == 2  # sin cambio real no hay versión

    history = versions(owner, org, agent_id)
    assert [v["version"] for v in history] == [2, 1]
    assert history[1]["instructions"] == "v1"  # la anterior se conserva tal cual
    old = owner.get(url(org, f"/{agent_id}/versions/1"))
    assert old.status_code == 200 and old.json()["instructions"] == "v1"
    assert owner.get(url(org, f"/{agent_id}/versions/9")).status_code == 404


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"autonomy_level": 4}, "L4"),
        ({"role": "coordinator"}, "coordinador"),
        ({"execution_limits": {"max_delegation_depth": 1}}, "Solo un coordinador"),
        ({"capabilities": ["Mayúsculas"]}, "Capacidad no válida"),
        ({"execution_limits": {"max_steps": 0}}, "max_steps"),
        ({"execution_limits": {"inventado": 1}}, "inventado"),
    ],
)
def test_invalid_enterprise_fields_are_rejected(
    logged_in: Factory, data: dict[str, Any], message: str
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    response = create(owner, org, **data)
    assert response.status_code == 422, response.text
    assert message in response.text


def test_coordinator_with_delegation_is_accepted(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    response = create(
        owner,
        org,
        role="coordinator",
        autonomy_level=3,
        execution_limits={"max_delegation_depth": 2, "max_steps": 40},
    )
    assert response.status_code == 201, response.text
    assert response.json()["execution_limits"]["max_steps"] == 40


def test_versions_are_isolated_and_need_read_permission(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    acme, beta = create_org(owner, "acme"), create_org(owner, "beta")
    agent_id = create(owner, acme).json()["id"]
    assert owner.get(url(beta, f"/{agent_id}/versions")).status_code == 404
    assert owner.get(url(beta, f"/{agent_id}/versions/1")).status_code == 404

    outsider = logged_in("outsider@example.com")
    assert outsider.get(url(acme, f"/{agent_id}/versions")).status_code == 404
    viewer = logged_in("viewer@example.com")
    add(owner, acme, "viewer@example.com", "viewer")
    assert viewer.get(url(acme, f"/{agent_id}/versions")).status_code == 200


def test_duplicate_keeps_behaviour_in_a_new_version_one(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent_id = create(owner, org, capabilities=["triage"]).json()["id"]
    owner.patch(url(org, f"/{agent_id}"), json={"instructions": "cambio"}, headers=HEADERS)
    copy = owner.post(url(org, f"/{agent_id}/duplicate"), headers=HEADERS).json()
    assert copy["version"] == 1 and copy["capabilities"] == ["triage"]
    assert copy["instructions"] == "cambio"


def test_versions_are_immutable_in_the_database(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent_id = create(owner, org).json()["id"]
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError, match="inmutable"):
        db.execute("UPDATE agent_versions SET instructions = 'x' WHERE agent_id = ?", (agent_id,))


def test_agent_with_runs_cannot_be_deleted(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent_id = create(owner, org).json()["id"]
    with database.connect() as db:
        db.execute(
            "INSERT INTO agent_runs (id, organization_id, agent_id) VALUES (?, ?, ?)",
            (str(uuid.uuid4()), org, agent_id),
        )
    response = owner.delete(url(org, f"/{agent_id}"), headers=HEADERS)
    assert response.status_code == 409
    assert owner.get(url(org, f"/{agent_id}")).status_code == 200
    disabled = owner.patch(url(org, f"/{agent_id}"), json={"status": "disabled"}, headers=HEADERS)
    assert disabled.status_code == 200


def test_migration_creates_version_one_for_existing_agents(tmp_path: Path) -> None:
    database = Database(tmp_path / "nexaro.db")
    run_migrations(database, all_migrations()[: REGISTRY - 1])
    agent_id = str(uuid.uuid4())
    with database.connect() as db:
        user_id = create_user(db, "antes@example.com", PASSWORD, approved=True)
        org_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO organizations (id, name, slug) VALUES (?, 'Acme', 'acme')", (org_id,)
        )
        db.execute(
            "INSERT INTO agents (id, organization_id, name, system_prompt, base_agent, tools,"
            " model, created_by)"
            " VALUES (?, ?, 'Antiguo', 'reglas', 'research', ?, 'qwen2.5:3b', ?)",
            (agent_id, org_id, json.dumps(["documents"]), user_id),
        )

    run_migrations(database, all_migrations())
    with database.connect() as db:
        agent = db.execute(
            "SELECT role, current_version FROM agents WHERE id = ?", (agent_id,)
        ).fetchone()
        version = db.execute(
            "SELECT * FROM agent_versions WHERE agent_id = ?", (agent_id,)
        ).fetchall()
    assert tuple(agent) == ("worker", 1)
    [v1] = version
    assert v1["version"] == 1 and v1["instructions"] == "reglas"
    assert json.loads(v1["tools"]) == ["documents"] and v1["model"] == "qwen2.5:3b"
    assert v1["autonomy_level"] == 2 and v1["created_by"] == user_id
    assert json.loads(v1["execution_limits"])["max_steps"] == 20
