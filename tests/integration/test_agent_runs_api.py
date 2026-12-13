"""API de ejecuciones (Enterprise M4): permisos por rol, idempotencia, aislamiento, cancelación,
resolución de bloqueos, bandera del bucle y actualización desde el esquema anterior."""

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from nexaro_api.bootstrap import all_migrations
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database, begin_write, run_migrations
from products.agent_runtime import engine
from tests.conftest import HEADERS, ORIGIN, FakeProvider
from tests.integration.test_org_agents import add, create, create_org

Factory = Callable[..., TestClient]
ENGINE = next(m.version for m in all_migrations() if m.name == "agent_run_engine")


def runs(org: str, suffix: str = "") -> str:
    return f"/api/organizations/{org}/runs{suffix}"


def start(client: TestClient, org: str, **body: Any) -> Any:
    return client.post(runs(org), json={"goal": "Analiza el repo", **body}, headers=HEADERS)


def test_member_runs_org_agent_with_its_version_and_limits(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    agent = create(owner, org, execution_limits={"max_steps": 7}).json()
    owner.patch(
        f"/api/organizations/{org}/agents/{agent['id']}",
        json={"instructions": "v2"},
        headers=HEADERS,
    )
    member = logged_in("member@example.com")
    add(owner, org, "member@example.com", "member")

    response = start(member, org, agent_id=agent["id"], idempotency_key="k-1")
    assert response.status_code == 201, response.text
    run = response.json()
    assert run["created"] and run["status"] == "pending" and run["agent_version"] == 2
    assert run["limits"]["max_steps"] == 7 and run["autonomy_level"] == 2

    again = start(member, org, agent_id=agent["id"], idempotency_key="k-1")
    assert again.status_code == 201 and not again.json()["created"]
    assert again.json()["id"] == run["id"]
    conflict = start(member, org, agent_id=agent["id"], idempotency_key="k-1", goal="Otro")
    assert conflict.status_code == 409

    detail = member.get(runs(org, f"/{run['id']}")).json()
    assert detail["steps"] == []  # el orquestador (M3) añadirá los pasos
    messages = member.get(runs(org, f"/{run['id']}/messages")).json()["messages"]
    assert [m["kind"] for m in messages] == ["task"]
    assert messages[0]["payload"] == {"goal": "Analiza el repo"}


def test_builtin_and_unavailable_agents(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    assert start(owner, org, builtin_agent="developer").status_code == 201
    assert start(owner, org, builtin_agent="inventado").status_code == 422
    assert start(owner, org).status_code == 422  # ningún agente
    both = start(owner, org, builtin_agent="developer", agent_id=str(uuid.uuid4()))
    assert both.status_code == 422
    disabled = create(owner, org, name="Apagado", status="disabled").json()
    assert start(owner, org, agent_id=disabled["id"]).status_code == 422
    other = create_org(owner, "beta")
    foreign = create(owner, other, name="Ajeno").json()
    assert start(owner, org, agent_id=foreign["id"]).status_code == 422


def test_roles_and_isolation(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org, beta = create_org(owner), create_org(owner, "beta")
    run_id = start(owner, org, builtin_agent="developer").json()["id"]
    viewer = logged_in("viewer@example.com")
    add(owner, org, "viewer@example.com", "viewer")
    assert start(viewer, org, builtin_agent="developer").status_code == 403
    assert viewer.get(runs(org)).status_code == 200
    assert viewer.post(runs(org, f"/{run_id}/cancel"), headers=HEADERS).status_code == 403

    for path in (f"/{run_id}", f"/{run_id}/messages"):
        assert owner.get(runs(beta, path)).status_code == 404
    assert owner.post(runs(beta, f"/{run_id}/cancel"), headers=HEADERS).status_code == 404
    outsider = logged_in("outsider@example.com")
    assert outsider.get(runs(org, f"/{run_id}")).status_code == 404
    assert owner.get(runs(beta)).json()["runs"] == []


def test_member_cancels_own_run_but_not_others(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    member, other = logged_in("member@example.com"), logged_in("other@example.com")
    add(owner, org, "member@example.com", "member")
    add(owner, org, "other@example.com", "member")
    mine = start(member, org, builtin_agent="developer").json()["id"]
    assert other.post(runs(org, f"/{mine}/cancel"), headers=HEADERS).status_code == 403
    cancelled = member.post(runs(org, f"/{mine}/cancel"), headers=HEADERS)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert member.post(runs(org, f"/{mine}/cancel"), headers=HEADERS).status_code == 409
    assert member.post(runs(org, f"/{mine}/cancel")).status_code == 403  # sin Origin
    listed = owner.get(runs(org), params={"status": "cancelled"}).json()["runs"]
    assert [r["id"] for r in listed] == [mine]


def test_resolve_needs_manage_and_a_blocked_run(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    member = logged_in("member@example.com")
    add(owner, org, "member@example.com", "member")
    run_id = start(member, org, builtin_agent="developer").json()["id"]
    body, resolve = {"action": "retry"}, runs(org, f"/{run_id}/resolve")
    assert owner.post(resolve, json=body, headers=HEADERS).status_code == 409  # no bloqueada

    with database.connect() as db:  # un paso con efecto incierto bloquea la ejecución
        begin_write(db)
        engine.add_steps(db, run_id, [engine.StepSpec("write", True, False)])
        step = engine.claim_next(db, "w", lease_ms=60_000)
        assert step is not None
        engine.fail_step(db, step, error_kind="crash", not_applied=False)
    assert member.post(resolve, json=body, headers=HEADERS).status_code == 403
    done = owner.post(resolve, json=body, headers=HEADERS)
    assert done.status_code == 200 and done.json()["status"] == "pending"


def test_loop_flag_starts_and_stops_cleanly(tmp_path: Path, provider: FakeProvider) -> None:
    settings = Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        agent_runs_enabled=True,
        agent_runs_poll_seconds=0.1,
    )
    with TestClient(create_app(settings, chat_provider=provider)) as client:
        assert client.get("/api/health").status_code == 200


def test_upgrade_keeps_runs_in_every_old_state(tmp_path: Path) -> None:
    database = Database(tmp_path / "nexaro.db")
    run_migrations(database, all_migrations()[: ENGINE - 1])
    old = ("queued", "running", "succeeded", "failed", "canceled")
    with database.connect() as db:
        org = str(uuid.uuid4())
        db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, 'Acme', 'acme')", (org,))
        agent = str(uuid.uuid4())
        db.execute(
            "INSERT INTO agents (id, organization_id, name) VALUES (?, ?, 'A')", (agent, org)
        )
        db.execute(
            "INSERT INTO agent_versions (organization_id, agent_id, version, role, base_agent,"
            " instructions, tools, autonomy_level, execution_limits)"
            " VALUES (?, ?, 1, 'worker', 'general', '', '[]', 2, '{}')",
            (org, agent),
        )
        ids = {}
        for state in old:
            ids[state] = str(uuid.uuid4())
            db.execute(
                "INSERT INTO agent_runs (id, organization_id, agent_id, status)"
                " VALUES (?, ?, ?, ?)",
                (ids[state], org, agent, state),
            )
        task = str(uuid.uuid4())
        db.execute(
            "INSERT INTO tasks (id, organization_id, agent_run_id, title) VALUES (?, ?, ?, 't')",
            (task, org, ids["queued"]),
        )

    run_migrations(database, all_migrations())
    with database.connect() as db:
        states = dict(db.execute("SELECT id, status FROM agent_runs").fetchall())
        assert [states[ids[s]] for s in old] == [
            "pending",
            "running",
            "completed",
            "failed",
            "cancelled",
        ]
        assert {r[0] for r in db.execute("SELECT agent_version FROM agent_runs")} == {1}
        assert db.execute("SELECT agent_run_id FROM tasks").fetchone()[0] == ids["queued"]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        limits = db.execute("SELECT limits_json FROM agent_runs LIMIT 1").fetchone()[0]
        assert json.loads(limits) == {}
