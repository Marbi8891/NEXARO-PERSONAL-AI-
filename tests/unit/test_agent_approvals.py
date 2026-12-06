"""Motor de aprobaciones (APEX M2) contra una base SQLite migrada de verdad: uso único, caducidad,
replay, vinculación a los parámetros exactos, ajenos, concurrencia e inmutabilidad en la base."""

import sqlite3
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database, begin_write
from nexaro_core.identity.service import create_user
from products.agent_runtime import approvals
from products.agent_runtime.approvals import (
    ApprovalDenied,
    ApprovalNotFound,
    ApprovalStateError,
    ApprovalValidationError,
    Operation,
)
from products.personal_ai import projects


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "nexaro.db")
    db.ensure_parent()
    migrate(db)
    return db


@pytest.fixture
def ids(database: Database) -> dict[str, str]:
    with database.connect() as db:
        alice = create_user(db, "alice@example.com", "correct-horse-battery", approved=True)
        bob = create_user(db, "bob@example.com", "correct-horse-battery", approved=True)
        p1 = projects.create_project(db, alice, {"name": "Uno"})["id"]
        p2 = projects.create_project(db, alice, {"name": "Dos"})["id"]
        bp = projects.create_project(db, bob, {"name": "De Bob"})["id"]
    return {"alice": alice, "bob": bob, "p1": p1, "p2": p2, "bp": bp}


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def conn(database: Database) -> Iterator[sqlite3.Connection]:
    with database.connect() as db:
        yield db


def op(ids: dict[str, str], **changes: Any) -> Operation:
    base: dict[str, Any] = {
        "user_id": ids["alice"],
        "project_id": ids["p1"],
        "tool": "workspace",
        "operation": "write_file",
        "params": {"path": "src/app.py", "size": 120},
    }
    base.update(changes)
    return Operation(**base)


def approved(conn: sqlite3.Connection, ids: dict[str, str], clock: Clock, **kw: Any) -> str:
    item = approvals.request_approval(conn, op(ids), clock=clock, **kw)
    approvals.decide(conn, ids["alice"], item["id"], approve=True, clock=clock)
    return str(item["id"])


# --- flujo correcto y denegación por defecto ---------------------------------------------


def test_request_is_pending_and_authorizes_nothing(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    item = approvals.request_approval(conn, op(ids), clock=clock)
    assert item["status"] == "pending" and len(item["digest"]) == 64
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, item["id"], op(ids), clock=clock)


def test_approved_operation_is_consumed_exactly_once(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    approval_id = approved(conn, ids, clock)
    used = approvals.consume(conn, approval_id, op(ids), clock=clock)
    assert used["status"] == "used" and used["used_at"] == int(clock.now)
    with pytest.raises(ApprovalDenied):  # replay
        approvals.consume(conn, approval_id, op(ids), clock=clock)


def test_unknown_approval_is_denied(conn: sqlite3.Connection, ids: dict[str, str]) -> None:
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, "00000000-0000-0000-0000-000000000000", op(ids))


def test_rejected_approval_cannot_be_used(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    item = approvals.request_approval(conn, op(ids), clock=clock)
    approvals.decide(conn, ids["alice"], item["id"], approve=False, clock=clock)
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, item["id"], op(ids), clock=clock)
    with pytest.raises(ApprovalStateError):  # no se decide dos veces
        approvals.decide(conn, ids["alice"], item["id"], approve=True, clock=clock)


# --- vinculación a la operación exacta ---------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"params": {"path": "src/app.py", "size": 121}},
        {"params": {"path": "../src/app.py", "size": 120}},
        {"params": {"path": "src/app.py", "size": 120, "extra": True}},
        {"operation": "delete_file"},
        {"tool": "git"},
        {"project_id": "p2"},
    ],
)
def test_any_change_to_the_operation_is_denied(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock, change: dict[str, Any]
) -> None:
    approval_id = approved(conn, ids, clock)
    if change.get("project_id") == "p2":
        change = {"project_id": ids["p2"]}
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, approval_id, op(ids, **change), clock=clock)
    # La aprobación sigue sin usar para la operación correcta.
    assert approvals.consume(conn, approval_id, op(ids), clock=clock)["status"] == "used"


def test_key_order_does_not_change_the_canonical_operation(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    approval_id = approved(conn, ids, clock)
    reordered = op(ids, params={"size": 120, "path": "src/app.py"})
    assert approvals.consume(conn, approval_id, reordered, clock=clock)["status"] == "used"


def test_another_user_cannot_see_decide_or_use_it(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    item = approvals.request_approval(conn, op(ids), clock=clock)
    with pytest.raises(ApprovalNotFound):
        approvals.get_approval(conn, ids["bob"], item["id"], clock=clock)
    with pytest.raises(ApprovalNotFound):
        approvals.decide(conn, ids["bob"], item["id"], approve=True, clock=clock)
    approvals.decide(conn, ids["alice"], item["id"], approve=True, clock=clock)
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, item["id"], op(ids, user_id=ids["bob"]), clock=clock)
    assert approvals.list_approvals(conn, ids["bob"], clock=clock) == []


def test_cannot_request_on_someone_elses_project(
    conn: sqlite3.Connection, ids: dict[str, str]
) -> None:
    with pytest.raises(ApprovalNotFound):
        approvals.request_approval(conn, op(ids, project_id=ids["bp"]))


# --- caducidad ---------------------------------------------------------------------------


def test_expired_approval_cannot_be_decided_nor_used(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    pending = approvals.request_approval(conn, op(ids), clock=clock, ttl_seconds=60)
    approval_id = approved(conn, ids, clock, ttl_seconds=60)
    clock.now += 60
    with pytest.raises(ApprovalStateError):
        approvals.decide(conn, ids["alice"], pending["id"], approve=True, clock=clock)
    with pytest.raises(ApprovalDenied):
        approvals.consume(conn, approval_id, op(ids), clock=clock)
    statuses = {
        a["id"]: a["status"] for a in approvals.list_approvals(conn, ids["alice"], clock=clock)
    }
    assert statuses == {pending["id"]: "expired", approval_id: "expired"}


@pytest.mark.parametrize("ttl", [0, -5, approvals.MAX_TTL_SECONDS + 1])
def test_ttl_is_bounded(conn: sqlite3.Connection, ids: dict[str, str], ttl: int) -> None:
    with pytest.raises(ApprovalValidationError):
        approvals.request_approval(conn, op(ids), ttl_seconds=ttl)


# --- validación --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"tool": "Shell; rm -rf /"},
        {"operation": ""},
        {"params": {"x": float("nan")}},
        {"params": {"x": object()}},
        {"params": {"blob": "x" * (approvals.MAX_PARAMS_BYTES + 1)}},
    ],
)
def test_invalid_operations_are_refused(
    conn: sqlite3.Connection, ids: dict[str, str], change: dict[str, Any]
) -> None:
    with pytest.raises(ApprovalValidationError):
        approvals.request_approval(conn, op(ids, **change))


# --- base de datos: inmutabilidad y concurrencia -----------------------------------------


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("params", '{"path":"/etc/passwd"}'),
        ("tool", "git"),
        ("digest", "0" * 64),
        ("expires_at", 9e9),
    ],
)
def test_database_refuses_to_change_an_approved_operation(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock, column: str, value: Any
) -> None:
    approval_id = approved(conn, ids, clock)
    with pytest.raises(sqlite3.IntegrityError):
        sql = f"UPDATE agent_approvals SET {column} = ? WHERE id = ?"  # noqa: S608 - columna fija
        conn.execute(sql, (value, approval_id))


def test_concurrent_consumers_only_one_wins(
    database: Database, ids: dict[str, str], clock: Clock
) -> None:
    with database.connect() as db:
        approval_id = approved(db, ids, clock)
    results: list[str] = []
    barrier = threading.Barrier(8)

    def worker() -> None:
        barrier.wait()
        try:
            with database.connect() as db:
                begin_write(db)
                approvals.consume(db, approval_id, op(ids), clock=clock)
            results.append("ok")
        except ApprovalDenied:
            results.append("denied")

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count("ok") == 1 and results.count("denied") == 7


def test_deleting_the_project_removes_its_approvals(
    conn: sqlite3.Connection, ids: dict[str, str], clock: Clock
) -> None:
    approved(conn, ids, clock)
    projects.delete_project(conn, ids["alice"], ids["p1"])
    assert approvals.list_approvals(conn, ids["alice"], clock=clock) == []
