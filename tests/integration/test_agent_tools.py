"""Herramientas en ejecución (Enterprise M6): el punto único de autorización, el manejador de
`documents.search`, la validación de salida y la API de activación por organización."""

import asyncio
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api import agent_tools
from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database, begin_write
from nexaro_core.identity import create_user
from products.agent_runtime import engine, tools
from products.agent_runtime.contracts import ExecutionLimits
from products.agent_runtime.runner import Runner
from products.personal_ai import documents
from tests.conftest import HEADERS, PASSWORD
from tests.integration.test_org_agents import add, create_org

Factory = Callable[..., TestClient]


@pytest.fixture
def store(tmp_path: Path) -> Database:
    db = Database(tmp_path / "tools.db")
    db.ensure_parent()
    migrate(db)
    return db


def setup(db: sqlite3.Connection, role: str = "member") -> tuple[str, str]:
    """Organización con un documento y un usuario con `role`."""
    user = create_user(db, f"{uuid.uuid4().hex[:8]}@example.com", PASSWORD, approved=True)
    org = str(uuid.uuid4())
    db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, 'Acme', ?)", (org, org))
    db.execute(
        "INSERT INTO memberships (id, organization_id, user_id, role_id) VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), org, user, role),
    )
    documents.create_document(
        db, org, user, "Política de vacaciones", "Las vacaciones se piden con un mes de antelación."
    )
    return org, user


def run_tool(
    store: Database,
    org: str,
    user: str,
    args: dict[str, Any],
    *,
    agent: str = "general",
    tool: str = "documents.search",
) -> str:
    with store.connect() as db:
        begin_write(db)
        run, _ = engine.create_run(
            db,
            organization_id=org,
            goal="Buscar la política",
            limits=ExecutionLimits(),
            autonomy_level=2,
            triggered_by=user,
            builtin_agent=agent,
            steps=[tools.step_spec(tool, args)],
        )
    return str(run["id"])


def drive(store: Database, ticks: int = 3) -> None:
    runner = Runner(store, agent_tools.handlers(store), lease_seconds=30)
    for _ in range(ticks):
        asyncio.run(runner.tick())


def outcome(store: Database, org: str, run_id: str) -> tuple[str, str | None, list[Any]]:
    with store.connect() as db:
        run = engine.get_run(db, org, run_id)
        messages = engine.list_messages(db, org, run_id)
    results = [m["payload"] for m in messages if m["kind"] == "result"]
    return run["status"], run["error_kind"], results


def test_documents_search_runs_end_to_end(store: Database) -> None:
    with store.connect() as db:
        begin_write(db)
        org, user = setup(db)
    run_id = run_tool(store, org, user, {"query": "vacaciones", "limit": 3})
    drive(store)
    status, _, results = outcome(store, org, run_id)
    assert status == "completed"
    [hit] = results[0]["hits"]
    assert hit["title"] == "Política de vacaciones" and "antelación" in hit["snippet"]


@pytest.mark.parametrize(
    ("prepare", "error"),
    [
        ("disable", "tool_disabled"),
        ("no_tool_agent", "agent_without_tool"),
        ("drop_membership", "permission_denied"),
        ("other_version", "tool_contract_mismatch"),
        ("bad_args", "invalid_input"),
    ],
)
def test_policy_is_checked_when_the_step_runs(store: Database, prepare: str, error: str) -> None:
    with store.connect() as db:
        begin_write(db)
        org, user = setup(db)
    agent = "tutor" if prepare == "no_tool_agent" else "general"
    run_id = run_tool(store, org, user, {"query": "vacaciones"}, agent=agent)
    with store.connect() as db:
        begin_write(db)
        if prepare == "disable":  # se desactiva después de crear el paso: vale lo de ahora
            tools.set_enabled(db, org, "documents.search", False, user)
        elif prepare == "drop_membership":
            db.execute("DELETE FROM memberships WHERE user_id = ?", (user,))
        elif prepare in ("other_version", "bad_args"):
            # Un paso manipulado en la base (no se puede hacer por la API) tampoco pasa.
            db.execute("DELETE FROM agent_runs WHERE id = ?", (run_id,))
            args = {"query": "x", "limit": 99} if prepare == "bad_args" else {"query": "x"}
            version = 7 if prepare == "other_version" else 1
            run, _ = engine.create_run(
                db,
                organization_id=org,
                goal="Buscar",
                limits=ExecutionLimits(),
                autonomy_level=2,
                triggered_by=user,
                builtin_agent="general",
                steps=[
                    engine.StepSpec(
                        "tool:documents.search",
                        False,
                        True,
                        input={"tool": "documents.search", "version": version, "args": args},
                    )
                ],
            )
            run_id = run["id"]
    drive(store)
    status, error_kind, results = outcome(store, org, run_id)
    assert (status, error_kind, results) == ("failed", error, [])


def test_invalid_output_fails_the_step(store: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    with store.connect() as db:
        begin_write(db)
        org, user = setup(db)
    monkeypatch.setitem(
        agent_tools._IMPLEMENTATIONS, "documents.search", lambda *_: {"hits": "no es lista"}
    )
    run_id = run_tool(store, org, user, {"query": "vacaciones"})
    drive(store)
    assert outcome(store, org, run_id) == ("failed", "invalid_output", [])


def test_tool_without_handler_blocks_without_running(store: Database) -> None:
    with store.connect() as db:
        begin_write(db)
        org, user = setup(db)
        tools.set_enabled(db, org, "python.unittest", True, user)
    run_id = run_tool(store, org, user, {}, tool="python.unittest")
    drive(store)
    assert outcome(store, org, run_id) == ("blocked", "no_handler", [])


def test_inventory_and_activation_api(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org, beta = create_org(owner), create_org(owner, "beta")
    listed = {t["name"]: t for t in owner.get(f"/api/organizations/{org}/tools").json()["tools"]}
    assert listed["documents.search"]["enabled"] and not listed["python.run"]["enabled"]
    assert listed["python.run"]["category"] == "execute" and listed["python.run"]["side_effects"]

    member = logged_in("member@example.com")
    add(owner, org, "member@example.com", "member")
    url = f"/api/organizations/{org}/tools/python.run"
    assert member.get(f"/api/organizations/{org}/tools").status_code == 200
    assert member.put(url, json={"enabled": True}, headers=HEADERS).status_code == 403
    assert owner.put(url, json={"enabled": True}).status_code == 403  # sin Origin
    done = owner.put(url, json={"enabled": True}, headers=HEADERS)
    assert done.status_code == 200 and done.json()["enabled"]
    unknown = owner.put(
        f"/api/organizations/{org}/tools/shell.exec", json={"enabled": True}, headers=HEADERS
    )
    assert unknown.status_code == 404
    # La activación es por organización.
    other = {t["name"]: t for t in owner.get(f"/api/organizations/{beta}/tools").json()["tools"]}
    assert not other["python.run"]["enabled"]
    outsider = logged_in("outsider@example.com")
    assert outsider.get(f"/api/organizations/{org}/tools").status_code == 404
    with database.connect() as db:
        actions = [r[0] for r in db.execute("SELECT action FROM audit_events")]
    assert "agent_tool.enable" in actions
