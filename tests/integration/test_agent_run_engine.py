"""Motor de ejecuciones (Enterprise M4) contra una base SQLite real migrada: estados, idempotencia,
reclamación concurrente, recuperación tras reinicio con y sin efectos, plazos, cancelación en
cascada, límites y bucle con manejadores."""

import asyncio
import itertools
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database, begin_write
from products.agent_runtime import engine
from products.agent_runtime.contracts import (
    ExecutionLimits,
    RiskLevel,
    ToolCategory,
    ToolContract,
    may_retry,
)
from products.agent_runtime.engine import StepOutcome, StepSpec
from products.agent_runtime.runner import Runner, StepFailedError

T0 = 1_800_000_000_000
LEASE = 60_000
READ = StepSpec("read", side_effects=False, idempotent=True, max_attempts=2)
WRITE = StepSpec("write", side_effects=True, idempotent=False, max_attempts=3)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "engine.db")
    db.ensure_parent()
    migrate(db)
    return db


@pytest.fixture
def conn(database: Database) -> Iterator[sqlite3.Connection]:
    with database.connect() as connection:
        yield connection


def org(db: sqlite3.Connection, slug: str = "acme") -> str:
    org_id = str(uuid.uuid4())
    db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, ?, ?)", (org_id, slug, slug))
    return org_id


def new_run(
    db: sqlite3.Connection, org_id: str, steps: tuple[StepSpec, ...] = (READ,), **kw: Any
) -> dict[str, Any]:
    kw.setdefault("limits", ExecutionLimits())
    run, created = engine.create_run(
        db,
        organization_id=org_id,
        goal=kw.pop("goal", "Revisar el repositorio"),
        autonomy_level=2,
        triggered_by=None,
        builtin_agent="developer",
        steps=steps,
        now=kw.pop("now", T0),
        **kw,
    )
    assert created
    return run


def status(db: sqlite3.Connection, run_id: str) -> str:
    return str(db.execute("SELECT status FROM agent_runs WHERE id = ?", (run_id,)).fetchone()[0])


def steps(db: sqlite3.Connection, run_id: str) -> list[tuple[str, int]]:
    rows = db.execute(
        "SELECT status, attempt FROM agent_run_steps WHERE run_id = ? ORDER BY seq", (run_id,)
    )
    return [(r[0], r[1]) for r in rows]


def test_happy_path_runs_steps_in_order_and_completes(conn: sqlite3.Connection) -> None:
    a = org(conn)
    run = new_run(conn, a, (READ, StepSpec("plan", False, True, input={"q": 1})))
    assert run["status"] == "pending" and run["agent"] == "developer"

    first = engine.claim_next(conn, "w1", lease_ms=LEASE, now=T0)
    assert first is not None and first.seq == 1 and status(conn, run["id"]) == "running"
    assert engine.claim_next(conn, "w2", lease_ms=LEASE, now=T0) is None  # uno por organización
    engine.complete_step(
        conn, first, StepOutcome({"ok": True}, [StepSpec("extra", False, True)]), now=T0 + 1
    )

    second = engine.claim_next(conn, "w1", lease_ms=LEASE, now=T0 + 2)
    assert second is not None and second.seq == 2 and second.input == {"q": 1}
    engine.complete_step(conn, second, StepOutcome(), now=T0 + 3)
    third = engine.claim_next(conn, "w1", lease_ms=LEASE, now=T0 + 4)
    assert third is not None and third.kind == "extra"
    engine.complete_step(conn, third, StepOutcome(), now=T0 + 5)

    assert status(conn, run["id"]) == "completed"
    kinds = [m["kind"] for m in engine.list_messages(conn, a, run["id"])]
    assert kinds == ["task", "task", "result"]  # objetivo, entrada del paso 2, salida del paso 1


def test_idempotency_returns_same_run_or_conflicts(conn: sqlite3.Connection) -> None:
    a = org(conn)
    run = new_run(conn, a, idempotency_key="k1")
    again, created = engine.create_run(
        conn,
        organization_id=a,
        goal="Revisar el repositorio",
        limits=ExecutionLimits(),
        autonomy_level=2,
        triggered_by=None,
        builtin_agent="developer",
        idempotency_key="k1",
    )
    assert not created and again["id"] == run["id"]
    with pytest.raises(engine.IdempotencyConflictError):
        engine.create_run(
            conn,
            organization_id=a,
            goal="Otro objetivo",
            limits=ExecutionLimits(),
            autonomy_level=2,
            triggered_by=None,
            builtin_agent="developer",
            idempotency_key="k1",
        )
    b = org(conn, "beta")  # la clave es por organización
    assert new_run(conn, b, idempotency_key="k1")["id"] != run["id"]


def test_two_concurrent_claimers_never_get_the_same_step(database: Database) -> None:
    with database.connect() as db:
        for i in range(3):
            new_run(db, org(db, f"org-{i}"))
    barrier, claimed, lock = threading.Barrier(6), [], threading.Lock()

    def worker(name: str) -> None:
        barrier.wait()
        with database.connect() as db:
            begin_write(db)
            step = engine.claim_next(db, name, lease_ms=LEASE, now=T0)
        with lock:
            claimed.append(step.id if step else None)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = [c for c in claimed if c]
    assert len(got) == 3 and len(set(got)) == 3  # tres organizaciones, tres pasos, sin repetir


@pytest.mark.parametrize(
    ("spec", "expected_step", "expected_run"),
    [
        (READ, ("pending", 2), "running"),  # sin efectos: se reintenta
        (StepSpec("put", True, True, max_attempts=2), ("pending", 2), "running"),  # idempotente
        (WRITE, ("blocked", 1), "blocked"),  # efecto incierto: decide una persona
        (StepSpec("read", False, True, max_attempts=1), ("failed", 1), "failed"),  # sin intentos
    ],
)
def test_restart_mid_step_never_repeats_an_uncertain_effect(
    conn: sqlite3.Connection, spec: StepSpec, expected_step: tuple[str, int], expected_run: str
) -> None:
    a = org(conn)
    run = new_run(conn, a, (spec,))
    assert engine.claim_next(conn, "muerto", lease_ms=LEASE, now=T0) is not None
    assert engine.recover_expired(conn, now=T0 + LEASE - 1) == 0  # aún vigente
    assert engine.recover_expired(conn, now=T0 + LEASE + 1) == 1
    assert steps(conn, run["id"]) == [expected_step]
    assert status(conn, run["id"]) == expected_run


def test_closing_after_losing_the_lease_changes_nothing(conn: sqlite3.Connection) -> None:
    a = org(conn)
    run = new_run(conn, a, (READ,))
    step = engine.claim_next(conn, "w1", lease_ms=LEASE, now=T0)
    assert step is not None
    engine.recover_expired(conn, now=T0 + LEASE + 1)  # otro proceso lo recuperó
    with pytest.raises(engine.LeaseLostError):
        engine.complete_step(conn, step, StepOutcome({"tarde": True}), now=T0 + LEASE + 2)
    assert steps(conn, run["id"]) == [("pending", 2)]


def test_failures_retry_block_or_fail(conn: sqlite3.Connection) -> None:
    a = org(conn)
    run = new_run(conn, a, (WRITE, READ))
    step = engine.claim_next(conn, "w", lease_ms=LEASE, now=T0)
    assert step is not None
    # Rechazado antes de ejecutar: con certeza no aplicado → reintento aunque tenga efectos.
    assert engine.fail_step(conn, step, error_kind="denied", not_applied=True, now=T0) == "pending"
    step = engine.claim_next(conn, "w", lease_ms=LEASE, now=T0 + 1)
    assert step is not None and step.attempt == 2
    assert engine.fail_step(conn, step, error_kind="crash", not_applied=False, now=T0) == "blocked"
    assert status(conn, run["id"]) == "blocked"

    engine.resolve_blocked(conn, a, run["id"], action="fail")
    assert status(conn, run["id"]) == "failed"
    assert steps(conn, run["id"]) == [("cancelled", 2), ("cancelled", 1)]


def test_human_retry_unblocks_with_one_more_attempt(conn: sqlite3.Connection) -> None:
    a = org(conn)
    run = new_run(conn, a, (StepSpec("write", True, False, max_attempts=1),))
    step = engine.claim_next(conn, "w", lease_ms=LEASE, now=T0)
    assert step is not None
    engine.fail_step(conn, step, error_kind="crash", not_applied=False, now=T0)
    with pytest.raises(engine.RunError):
        engine.resolve_blocked(conn, a, run["id"], action="nada")
    engine.resolve_blocked(conn, a, run["id"], action="retry")
    assert status(conn, run["id"]) == "pending"
    again = engine.claim_next(conn, "w", lease_ms=LEASE, now=T0 + 1)
    assert again is not None and again.attempt == 2 and again.max_attempts == 2


def test_deadline_cancels_run_and_children(conn: sqlite3.Connection) -> None:
    a = org(conn)
    limits = ExecutionLimits(max_seconds=10, max_delegation_depth=1)
    parent = new_run(conn, a, (READ,), limits=limits)
    child = new_run(
        conn, a, (READ,), limits=ExecutionLimits(max_seconds=10), parent_run_id=parent["id"]
    )
    assert engine.expire_deadlines(conn, now=T0 + 9_000) == 0
    # Fuera de plazo no se reclama nada.
    assert engine.claim_next(conn, "w", lease_ms=LEASE, now=T0 + 10_001) is None
    assert engine.expire_deadlines(conn, now=T0 + 10_001) == 1
    assert status(conn, parent["id"]) == status(conn, child["id"]) == "cancelled"
    assert engine.get_run(conn, a, child["id"])["error_kind"] == "deadline"


def test_cancel_cascades_and_running_step_loses_its_lease(conn: sqlite3.Connection) -> None:
    a = org(conn)
    parent = new_run(conn, a, (READ,), limits=ExecutionLimits(max_delegation_depth=1))
    child = new_run(conn, a, (READ,), limits=ExecutionLimits(), parent_run_id=parent["id"])
    # El padre espera a su hija (M3): el paso en curso es el de la hija.
    step = engine.claim_next(conn, "w", lease_ms=LEASE, now=T0)
    assert step is not None and step.run_id == child["id"]
    engine.cancel_run(conn, a, parent["id"])
    assert status(conn, parent["id"]) == status(conn, child["id"]) == "cancelled"
    with pytest.raises(engine.LeaseLostError):
        engine.complete_step(conn, step, StepOutcome(), now=T0 + 1)
    with pytest.raises(engine.RunError):
        engine.cancel_run(conn, a, parent["id"])  # ya terminó
    assert [m["kind"] for m in engine.list_messages(conn, a, child["id"])][-1] == "cancel"


def test_limits_steps_and_delegation(conn: sqlite3.Connection) -> None:
    a = org(conn)
    with pytest.raises(engine.RunError, match="límite de 1 pasos"):
        new_run(conn, a, (READ, READ), limits=ExecutionLimits(max_steps=1))
    parent = new_run(conn, a, (), limits=ExecutionLimits(max_steps=5))  # no puede delegar
    with pytest.raises(engine.RunError, match="delegación"):
        new_run(conn, a, (), limits=ExecutionLimits(max_steps=5), parent_run_id=parent["id"])
    delegating = new_run(conn, a, (), limits=ExecutionLimits(max_steps=5, max_delegation_depth=1))
    with pytest.raises(engine.RunError, match="delegación"):
        new_run(conn, a, (), limits=ExecutionLimits(max_steps=6), parent_run_id=delegating["id"])
    b = org(conn, "beta")
    with pytest.raises(engine.RunNotFoundError):  # el origen debe ser de la misma organización
        new_run(conn, b, (), parent_run_id=delegating["id"])


def test_runs_and_messages_are_isolated_by_organization(conn: sqlite3.Connection) -> None:
    a, b = org(conn), org(conn, "beta")
    run = new_run(conn, a)
    for fn in (engine.get_run, engine.list_steps, engine.list_messages):
        with pytest.raises(engine.RunNotFoundError):
            fn(conn, b, run["id"])
    assert engine.list_runs(conn, b) == []
    with pytest.raises(sqlite3.IntegrityError, match="solo anexado"):
        conn.execute("UPDATE agent_messages SET payload = '{}'")


def test_retry_rule_matches_the_contract() -> None:
    """`retry_allowed` es la misma regla que `contracts.may_retry`."""
    for effects, idem, not_applied, attempt in itertools.product(
        (False, True), (False, True), (False, True), (1, 2, 3)
    ):
        tool = ToolContract(
            name="t",
            version=1,
            category=ToolCategory.WRITE if effects else ToolCategory.READ,
            risk=RiskLevel.LOW,
            side_effects=effects,
            idempotent=idem,
            required_permission="agents:run",
            timeout_seconds=1,
            input_schema={"type": "object"},
            output_schema={"type": "object"},
        )
        expected = may_retry(
            tool, attempt=attempt, max_attempts=3, definitely_not_applied=not_applied
        )
        assert engine.retry_allowed(effects, idem, attempt, 3, not_applied) == expected


def test_runner_processes_blocks_and_fails(database: Database) -> None:
    with database.connect() as db:
        a = org(db)
        # Reloj real: el bucle usa la hora actual.
        ok = new_run(db, a, (StepSpec("echo", False, True, input={"x": 1}),), now=None)
        b = org(db, "beta")
        unknown = new_run(db, b, (StepSpec("nadie", False, True),), now=None)
        c = org(db, "gamma")
        failing = new_run(db, c, (StepSpec("boom", True, False),), now=None)

    async def echo(step: engine.ClaimedStep) -> StepOutcome:
        return StepOutcome({"echo": step.input})

    async def boom(step: engine.ClaimedStep) -> StepOutcome:
        raise StepFailedError("rejected", not_applied=False)

    runner = Runner(database, {"echo": echo, "boom": boom}, lease_seconds=30)
    for _ in range(5):
        asyncio.run(runner.tick())
    with database.connect() as db:
        assert status(db, ok["id"]) == "completed"
        assert engine.list_messages(db, a, ok["id"])[-1]["payload"] == {"echo": {"x": 1}}
        assert status(db, unknown["id"]) == "blocked"
        assert engine.get_run(db, b, unknown["id"])["error_kind"] == "no_handler"
        assert status(db, failing["id"]) == "blocked"  # efecto incierto
        assert engine.get_run(db, c, failing["id"])["error_kind"] == "uncertain_effect"


def test_runner_times_out_a_slow_handler(database: Database) -> None:
    with database.connect() as db:
        run = new_run(db, org(db), (StepSpec("slow", False, True, max_attempts=1),), now=None)

    async def slow(step: engine.ClaimedStep) -> StepOutcome:
        await asyncio.sleep(5)
        return StepOutcome()

    runner = Runner(database, {"slow": slow}, lease_seconds=30)
    # Arrendamiento de 6 s menos el margen de 5 s: el manejador dispone de 1 s.
    runner.lease_seconds = 6
    asyncio.run(runner.tick())
    with database.connect() as db:
        assert status(db, run["id"]) == "failed"
        assert steps(db, run["id"]) == [("failed", 1)]
