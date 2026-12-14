"""Motor de ejecuciones de agentes (Enterprise M4, ADR-EAP-002).

Ejecuciones (`agent_runs`), pasos (`agent_run_steps`) y mensajes (`agent_messages`, solo anexado)
en SQLite, sin broker ni workers externos. Las funciones de este módulo son síncronas y esperan una
transacción de escritura abierta (`begin_write`, que es `BEGIN IMMEDIATE`): con un único escritor,
leer el candidato y reclamarlo en la misma transacción es atómico.

Reglas que protegen los tests:

- **Estados:** toda transición pasa por `contracts.transition`.
- **Un paso cada vez por organización**, y dentro de una ejecución en orden (`seq`).
- **Un padre espera a sus hijas (M3):** no se reclama ningún paso de una ejecución con
  subejecuciones activas; mientras, el padre queda en `waiting`.
- **Idempotencia:** la misma `idempotency_key` en la organización devuelve la ejecución existente;
  con otro objetivo u otro agente es un conflicto.
- **Arrendamientos:** solo quien reclamó un paso puede cerrarlo, y solo mientras sea suyo.
- **Nunca se repite un efecto incierto:** un paso con efectos y no idempotente que falla sin certeza
  de no haberse aplicado (incluido un arrendamiento vencido tras un reinicio) queda `blocked`, y la
  ejecución también: decide una persona.
- **Plazos:** una ejecución que supera su `deadline_at` se cancela con sus subejecuciones.
- **Límites:** `max_steps` de la ejecución; una delegación nunca recibe más que su origen.
- **Sin contenido en los pasos:** entradas y salidas son mensajes; el paso guarda su digest.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from products.agent_runtime.contracts import (
    TERMINAL_STATUSES,
    AgentMessage,
    ExecutionLimits,
    TaskStatus,
    transition,
)

ORCHESTRATOR = "orchestrator"  # emisor de entradas y cancelaciones del propio motor
USER = "user"  # emisor del objetivo inicial
MAX_GOAL_CHARS = 8000
MAX_IDEMPOTENCY_KEY = 128


class RunError(ValueError):
    """Petición no válida (mensaje apto para el usuario)."""


class IdempotencyConflictError(RunError):
    """La clave ya se usó para otra ejecución."""


class RunNotFoundError(LookupError):
    pass


class LeaseLostError(RuntimeError):
    """El paso ya no pertenece a quien intenta cerrarlo (caducó, se canceló o se recuperó)."""


@dataclass(frozen=True)
class StepSpec:
    """Un paso por crear. `side_effects` e `idempotent` vendrán del contrato de herramienta (M6)."""

    kind: str
    side_effects: bool
    idempotent: bool
    max_attempts: int = 1
    input: dict[str, Any] | None = None


@dataclass(frozen=True)
class ClaimedStep:
    id: str
    organization_id: str
    run_id: str
    seq: int
    kind: str
    side_effects: bool
    idempotent: bool
    attempt: int
    max_attempts: int
    lease_owner: str
    lease_expires_at: int
    agent: str  # referencia del agente de la ejecución (id o integrado)
    input: dict[str, Any] | None = None


@dataclass
class StepOutcome:
    """Lo que devuelve un manejador: salida y, si acaso, los pasos siguientes."""

    output: dict[str, Any] | None = None
    next_steps: list[StepSpec] = field(default_factory=list)


def now_ms() -> int:
    """Reloj de pared: los arrendamientos y plazos deben sobrevivir a un reinicio."""
    return int(time.time() * 1000)


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def append_message(
    db: sqlite3.Connection,
    *,
    organization_id: str,
    run_id: str,
    sender: str,
    recipient: str,
    kind: str,
    payload: dict[str, Any],
    step_id: str | None = None,
) -> str:
    """Valida con `AgentMessage` v1 (tamaño, emisor ≠ receptor) y anexa."""
    try:
        message = AgentMessage(
            message_id=uuid.uuid4(),
            organization_id=organization_id,
            run_id=uuid.UUID(run_id),
            step_id=uuid.UUID(step_id) if step_id else None,
            sender=sender,
            recipient=recipient,
            kind=kind,  # type: ignore[arg-type]
            payload=payload,
            created_at=datetime.now(timezone.utc),
        )
    except ValidationError as error:
        raise RunError(f"Mensaje no válido: {error.errors()[0]['msg']}") from None
    db.execute(
        "INSERT INTO agent_messages (id, organization_id, run_id, step_id, sender, recipient,"
        " kind, payload, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            str(message.message_id),
            organization_id,
            run_id,
            step_id,
            sender,
            recipient,
            kind,
            _canonical(payload),
            message.created_at.isoformat(),
        ),
    )
    return str(message.message_id)


# --- ejecuciones -----------------------------------------------------------------------------


def _run_row(
    db: sqlite3.Connection, run_id: str, organization_id: str | None = None
) -> sqlite3.Row:
    sql = "SELECT * FROM agent_runs WHERE id = ?"
    params: tuple[Any, ...] = (run_id,)
    if organization_id is not None:
        sql += " AND organization_id = ?"
        params = (run_id, organization_id)
    row: sqlite3.Row | None = db.execute(sql, params).fetchone()
    if row is None:
        raise RunNotFoundError
    return row


def _agent_ref(row: sqlite3.Row) -> str:
    return str(row["agent_id"] or row["builtin_agent"])


def _set_run_status(
    db: sqlite3.Connection, run_id: str, target: TaskStatus, *, error_kind: str | None = None
) -> None:
    current = TaskStatus(_run_row(db, run_id)["status"])
    if current == target:
        return
    transition(current, target)
    sets = ["status = ?", "updated_at = CURRENT_TIMESTAMP"]
    params: list[Any] = [target.value]
    if target is TaskStatus.RUNNING:
        sets.append("started_at = COALESCE(started_at, CURRENT_TIMESTAMP)")
    if target in TERMINAL_STATUSES:
        sets.append("finished_at = CURRENT_TIMESTAMP")
    if error_kind is not None:
        sets.append("error_kind = ?")
        params.append(error_kind)
    db.execute(f"UPDATE agent_runs SET {', '.join(sets)} WHERE id = ?", (*params, run_id))  # noqa: S608  # nosec B608 - columnas fijas


def create_run(
    db: sqlite3.Connection,
    *,
    organization_id: str,
    goal: str,
    limits: ExecutionLimits,
    autonomy_level: int,
    triggered_by: str | None,
    agent_id: str | None = None,
    agent_version: int | None = None,
    builtin_agent: str | None = None,
    idempotency_key: str | None = None,
    parent_run_id: str | None = None,
    request_id: str | None = None,
    steps: Sequence[StepSpec] = (),
    now: int | None = None,
) -> tuple[dict[str, Any], bool]:
    """Crea una ejecución `pending` con el objetivo como primer mensaje. Devuelve
    `(ejecución, creada)`: con una clave ya usada y la misma petición, `creada` es False."""
    if (agent_id is None) == (builtin_agent is None):
        raise RunError("Indica un agente de organización o uno integrado, no ambos")
    goal = goal.strip()
    if not goal or len(goal) > MAX_GOAL_CHARS:
        raise RunError(f"El objetivo es obligatorio y como máximo de {MAX_GOAL_CHARS} caracteres")
    if idempotency_key is not None and not 1 <= len(idempotency_key) <= MAX_IDEMPOTENCY_KEY:
        raise RunError("Clave de idempotencia no válida")
    goal_digest = _digest(goal)
    agent_ref = agent_id or builtin_agent

    if idempotency_key is not None:
        existing = db.execute(
            "SELECT id, goal_digest, agent_id, builtin_agent FROM agent_runs"
            " WHERE organization_id = ? AND idempotency_key = ?",
            (organization_id, idempotency_key),
        ).fetchone()
        if existing is not None:
            if (existing["goal_digest"], _agent_ref(existing)) != (goal_digest, agent_ref):
                raise IdempotencyConflictError(
                    "La clave de idempotencia ya se usó con otra petición"
                )
            return get_run(db, organization_id, existing["id"]), False

    if parent_run_id is not None:
        parent = _run_row(db, parent_run_id, organization_id)
        if TaskStatus(parent["status"]) in TERMINAL_STATUSES:
            raise RunError("La ejecución de origen ya terminó")
        parent_limits = ExecutionLimits.model_validate_json(parent["limits_json"])
        if not parent_limits.allows_delegation_of(limits):
            raise RunError("Una delegación no puede recibir más límites que su origen")
        if autonomy_level > parent["autonomy_level"]:
            raise RunError("Una delegación no puede tener más autonomía que su origen")

    now = now_ms() if now is None else now
    run_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO agent_runs (id, organization_id, agent_id, agent_version, builtin_agent,"
        " parent_run_id, triggered_by, status, goal_digest, idempotency_key, autonomy_level,"
        " limits_json, deadline_at, request_id, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
        (
            run_id,
            organization_id,
            agent_id,
            agent_version,
            builtin_agent,
            parent_run_id,
            triggered_by,
            goal_digest,
            idempotency_key,
            autonomy_level,
            _canonical(limits.model_dump(mode="json")),
            now + limits.max_seconds * 1000,
            request_id,
        ),
    )
    append_message(
        db,
        organization_id=organization_id,
        run_id=run_id,
        sender=USER,
        recipient=str(agent_ref),
        kind="task",
        payload={"goal": goal},
    )
    if steps:
        add_steps(db, run_id, steps)
    return get_run(db, organization_id, run_id), True


def add_steps(db: sqlite3.Connection, run_id: str, steps: Sequence[StepSpec]) -> list[str]:
    """Añade pasos al final, respetando `max_steps`. La ejecución no debe haber terminado."""
    run = _run_row(db, run_id)
    if TaskStatus(run["status"]) in TERMINAL_STATUSES:
        raise RunError("La ejecución ya terminó")
    limits = ExecutionLimits.model_validate_json(run["limits_json"])
    last = db.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM agent_run_steps WHERE run_id = ?", (run_id,)
    ).fetchone()[0]
    if last + len(steps) > limits.max_steps:
        raise RunError(f"La ejecución superaría su límite de {limits.max_steps} pasos")
    ids = []
    for offset, spec in enumerate(steps, start=1):
        if not 1 <= spec.max_attempts <= 10:
            raise RunError("max_attempts debe estar entre 1 y 10")
        step_id = str(uuid.uuid4())
        message_id = None
        if spec.input is not None:
            message_id = append_message(
                db,
                organization_id=run["organization_id"],
                run_id=run_id,
                step_id=step_id,
                sender=ORCHESTRATOR,
                recipient=_agent_ref(run),
                kind="task",
                payload=spec.input,
            )
        db.execute(
            "INSERT INTO agent_run_steps (id, organization_id, run_id, seq, kind, side_effects,"
            " idempotent, max_attempts, input_message_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                step_id,
                run["organization_id"],
                run_id,
                last + offset,
                spec.kind,
                int(spec.side_effects),
                int(spec.idempotent),
                spec.max_attempts,
                message_id,
            ),
        )
        ids.append(step_id)
    return ids


def get_run(db: sqlite3.Connection, organization_id: str, run_id: str) -> dict[str, Any]:
    row = _run_row(db, run_id, organization_id)
    item = {k: row[k] for k in row.keys() if k not in ("limits_json", "goal_digest")}  # noqa: SIM118 - Row itera valores
    item["limits"] = json.loads(row["limits_json"])
    item["agent"] = _agent_ref(row)
    return item


def list_runs(
    db: sqlite3.Connection, organization_id: str, *, status: str | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    sql = "SELECT id FROM agent_runs WHERE organization_id = ?"
    params: list[Any] = [organization_id]
    if status is not None:
        sql += " AND status = ?"
        params.append(status)
    sql += " ORDER BY created_at DESC, id LIMIT ?"
    params.append(max(1, min(limit, 200)))
    return [get_run(db, organization_id, r["id"]) for r in db.execute(sql, params).fetchall()]


def list_steps(db: sqlite3.Connection, organization_id: str, run_id: str) -> list[dict[str, Any]]:
    _run_row(db, run_id, organization_id)
    rows = db.execute(
        "SELECT id, seq, kind, side_effects, idempotent, status, attempt, max_attempts,"
        " result_digest, error_kind, started_at, finished_at FROM agent_run_steps"
        " WHERE run_id = ? ORDER BY seq",
        (run_id,),
    ).fetchall()
    return [
        {**dict(r), "side_effects": bool(r["side_effects"]), "idempotent": bool(r["idempotent"])}
        for r in rows
    ]


def list_messages(
    db: sqlite3.Connection, organization_id: str, run_id: str
) -> list[dict[str, Any]]:
    _run_row(db, run_id, organization_id)
    rows = db.execute(
        "SELECT id, step_id, sender, recipient, kind, payload, created_at FROM agent_messages"
        " WHERE run_id = ? ORDER BY created_at, rowid",
        (run_id,),
    ).fetchall()
    return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]


# --- reclamar y cerrar pasos -----------------------------------------------------------------


def claim_next(
    db: sqlite3.Connection, owner: str, *, lease_ms: int, now: int | None = None
) -> ClaimedStep | None:
    """Reclama el siguiente paso: el primero sin terminar de su ejecución, de una ejecución activa
    y dentro de plazo, en una organización sin ningún paso en curso."""
    now = now_ms() if now is None else now
    row = db.execute(
        "SELECT s.*, COALESCE(r.agent_id, r.builtin_agent) AS agent FROM agent_run_steps s"
        " JOIN agent_runs r ON r.id = s.run_id AND r.organization_id = s.organization_id"
        " WHERE s.status = 'pending' AND r.status IN ('pending', 'running', 'waiting')"
        " AND (r.deadline_at IS NULL OR r.deadline_at > ?)"
        " AND NOT EXISTS (SELECT 1 FROM agent_runs c WHERE c.parent_run_id = r.id"
        "                 AND c.status IN ('pending', 'running', 'waiting', 'blocked'))"
        " AND s.seq = (SELECT MIN(x.seq) FROM agent_run_steps x WHERE x.run_id = s.run_id"
        "              AND x.status NOT IN ('completed', 'cancelled'))"
        " AND NOT EXISTS (SELECT 1 FROM agent_run_steps y"
        "                 WHERE y.organization_id = s.organization_id AND y.status = 'running')"
        " ORDER BY s.created_at, s.seq LIMIT 1",
        (now,),
    ).fetchone()
    if row is None:
        return None
    expires = now + lease_ms
    claimed = db.execute(
        "UPDATE agent_run_steps SET status = 'running', lease_owner = ?, lease_expires_at = ?,"
        " started_at = ? WHERE id = ? AND status = 'pending'",
        (owner, expires, now, row["id"]),
    )
    if claimed.rowcount != 1:
        return None
    _set_run_status(db, row["run_id"], TaskStatus.RUNNING)
    payload = None
    if row["input_message_id"]:
        text = db.execute(
            "SELECT payload FROM agent_messages WHERE id = ?", (row["input_message_id"],)
        ).fetchone()[0]
        payload = json.loads(text)
    return ClaimedStep(
        id=row["id"],
        organization_id=row["organization_id"],
        run_id=row["run_id"],
        seq=row["seq"],
        kind=row["kind"],
        side_effects=bool(row["side_effects"]),
        idempotent=bool(row["idempotent"]),
        attempt=row["attempt"],
        max_attempts=row["max_attempts"],
        lease_owner=owner,
        lease_expires_at=expires,
        agent=row["agent"],
        input=payload,
    )


def _owned(db: sqlite3.Connection, step: ClaimedStep, now: int) -> None:
    row = db.execute(
        "SELECT status, lease_owner, lease_expires_at FROM agent_run_steps WHERE id = ?",
        (step.id,),
    ).fetchone()
    if (
        row is None
        or row["status"] != "running"
        or row["lease_owner"] != step.lease_owner
        or row["lease_expires_at"] < now
    ):
        raise LeaseLostError


def has_active_children(db: sqlite3.Connection, run_id: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM agent_runs WHERE parent_run_id = ? AND status IN"
            " ('pending', 'running', 'waiting', 'blocked') LIMIT 1",
            (run_id,),
        ).fetchone()
        is not None
    )


def children(db: sqlite3.Connection, run_id: str) -> list[sqlite3.Row]:
    """Subejecuciones directas con su clave de idempotencia (la subtarea que las creó)."""
    return db.execute(
        "SELECT id, status, error_kind, idempotency_key, COALESCE(agent_id, builtin_agent) AS agent"
        " FROM agent_runs WHERE parent_run_id = ? ORDER BY created_at, rowid",
        (run_id,),
    ).fetchall()


def result_payloads(db: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    """Salidas de los pasos de una ejecución, en orden."""
    rows = db.execute(
        "SELECT m.payload FROM agent_messages m"
        " JOIN agent_run_steps s ON s.output_message_id = m.id"
        " WHERE s.run_id = ? ORDER BY s.seq",
        (run_id,),
    ).fetchall()
    return [json.loads(r["payload"]) for r in rows]


def goal(db: sqlite3.Connection, run_id: str) -> str:
    """El objetivo con el que se creó la ejecución (primer mensaje)."""
    row = db.execute(
        "SELECT payload FROM agent_messages WHERE run_id = ? AND kind = 'task' AND sender = ?"
        " ORDER BY created_at, rowid LIMIT 1",
        (run_id, USER),
    ).fetchone()
    return str(json.loads(row["payload"]).get("goal", "")) if row else ""


def _finish_run_if_done(db: sqlite3.Connection, run_id: str) -> None:
    open_steps = db.execute(
        "SELECT COUNT(*) FROM agent_run_steps WHERE run_id = ? AND status NOT IN"
        " ('completed', 'cancelled')",
        (run_id,),
    ).fetchone()[0]
    if open_steps == 0:
        _set_run_status(db, run_id, TaskStatus.COMPLETED)


def complete_step(
    db: sqlite3.Connection, step: ClaimedStep, outcome: StepOutcome, now: int | None = None
) -> None:
    """Cierra el paso con su salida, añade los siguientes y, si no queda nada, completa la
    ejecución. Si el paso ya no es de quien lo cierra, `LeaseLostError` y no cambia nada."""
    now = now_ms() if now is None else now
    _owned(db, step, now)
    output_id = digest = None
    if outcome.output is not None:
        output_id = append_message(
            db,
            organization_id=step.organization_id,
            run_id=step.run_id,
            step_id=step.id,
            sender=step.agent,
            recipient=ORCHESTRATOR,
            kind="result",
            payload=outcome.output,
        )
        digest = _digest(_canonical(outcome.output))
    db.execute(
        "UPDATE agent_run_steps SET status = 'completed', lease_owner = NULL,"
        " lease_expires_at = NULL, finished_at = ?, output_message_id = ?, result_digest = ?"
        " WHERE id = ?",
        (now, output_id, digest, step.id),
    )
    if outcome.next_steps:
        add_steps(db, step.run_id, outcome.next_steps)
    if has_active_children(db, step.run_id):
        _set_run_status(db, step.run_id, TaskStatus.WAITING)
    _finish_run_if_done(db, step.run_id)


def retry_allowed(
    side_effects: bool, idempotent: bool, attempt: int, max_attempts: int, not_applied: bool
) -> bool:
    """Misma regla que `contracts.may_retry` (el test lo comprueba contra ella), sin necesitar el
    contrato de herramienta, que llega en M6."""
    if attempt >= max_attempts:
        return False
    return not side_effects or idempotent or not_applied


def _uncertain_effect(side_effects: bool, idempotent: bool, not_applied: bool) -> bool:
    return side_effects and not idempotent and not not_applied


def _cancel_open_steps(db: sqlite3.Connection, run_id: str) -> None:
    db.execute(
        "UPDATE agent_run_steps SET status = 'cancelled', lease_owner = NULL,"
        " lease_expires_at = NULL WHERE run_id = ? AND status IN ('pending', 'running',"
        " 'waiting', 'blocked')",
        (run_id,),
    )


def _fail(
    db: sqlite3.Connection,
    step_id: str,
    run_id: str,
    *,
    side_effects: bool,
    idempotent: bool,
    attempt: int,
    max_attempts: int,
    error_kind: str,
    not_applied: bool,
    now: int,
) -> str:
    """Decide y aplica el destino de un paso fallido. Devuelve el estado nuevo del paso."""
    if retry_allowed(side_effects, idempotent, attempt, max_attempts, not_applied):
        db.execute(
            "UPDATE agent_run_steps SET status = 'pending', attempt = attempt + 1,"
            " lease_owner = NULL, lease_expires_at = NULL, error_kind = ? WHERE id = ?",
            (error_kind, step_id),
        )
        return "pending"
    if _uncertain_effect(side_effects, idempotent, not_applied):
        db.execute(
            "UPDATE agent_run_steps SET status = 'blocked', lease_owner = NULL,"
            " lease_expires_at = NULL, error_kind = ?, finished_at = ? WHERE id = ?",
            (error_kind, now, step_id),
        )
        _set_run_status(db, run_id, TaskStatus.BLOCKED, error_kind="uncertain_effect")
        return "blocked"
    db.execute(
        "UPDATE agent_run_steps SET status = 'failed', lease_owner = NULL,"
        " lease_expires_at = NULL, error_kind = ?, finished_at = ? WHERE id = ?",
        (error_kind, now, step_id),
    )
    _cancel_open_steps(db, run_id)
    _set_run_status(db, run_id, TaskStatus.FAILED, error_kind=error_kind)
    return "failed"


def fail_step(
    db: sqlite3.Connection,
    step: ClaimedStep,
    *,
    error_kind: str,
    not_applied: bool,
    now: int | None = None,
) -> str:
    """`not_applied`: hay certeza de que el efecto no llegó a aplicarse (p. ej. se rechazó antes
    de ejecutar). Un tiempo agotado o una excepción a mitad NO es esa certeza."""
    now = now_ms() if now is None else now
    _owned(db, step, now)
    return _fail(
        db,
        step.id,
        step.run_id,
        side_effects=step.side_effects,
        idempotent=step.idempotent,
        attempt=step.attempt,
        max_attempts=step.max_attempts,
        error_kind=error_kind[:64],
        not_applied=not_applied,
        now=now,
    )


def block_step(
    db: sqlite3.Connection, step: ClaimedStep, error_kind: str, now: int | None = None
) -> None:
    """Bloquea paso y ejecución sin intentar nada (p. ej. no hay manejador para ese tipo)."""
    now = now_ms() if now is None else now
    _owned(db, step, now)
    db.execute(
        "UPDATE agent_run_steps SET status = 'blocked', lease_owner = NULL,"
        " lease_expires_at = NULL, error_kind = ?, finished_at = ? WHERE id = ?",
        (error_kind[:64], now, step.id),
    )
    _set_run_status(db, step.run_id, TaskStatus.BLOCKED, error_kind=error_kind[:64])


# --- recuperación, plazos, cancelación y desbloqueo -------------------------------------------


def recover_expired(db: sqlite3.Connection, now: int | None = None) -> int:
    """Pasos `running` con arrendamiento vencido (reinicio o proceso colgado). Sin certeza de no
    aplicación: sin efectos o idempotente → se reintenta si quedan intentos; con efectos y no
    idempotente → `blocked`. Devuelve cuántos pasos recuperó."""
    now = now_ms() if now is None else now
    rows = db.execute(
        "SELECT id, run_id, side_effects, idempotent, attempt, max_attempts FROM agent_run_steps"
        " WHERE status = 'running' AND lease_expires_at < ?",
        (now,),
    ).fetchall()
    for r in rows:
        _fail(
            db,
            r["id"],
            r["run_id"],
            side_effects=bool(r["side_effects"]),
            idempotent=bool(r["idempotent"]),
            attempt=r["attempt"],
            max_attempts=r["max_attempts"],
            error_kind="lease_expired",
            not_applied=False,
            now=now,
        )
    return len(rows)


def _descendants(db: sqlite3.Connection, run_id: str) -> list[str]:
    rows = db.execute(
        "WITH RECURSIVE tree(id) AS (SELECT ? UNION SELECT r.id FROM agent_runs r"
        " JOIN tree t ON r.parent_run_id = t.id) SELECT id FROM tree",
        (run_id,),
    ).fetchall()
    return [r["id"] for r in rows]


def cancel_run(
    db: sqlite3.Connection, organization_id: str, run_id: str, *, reason: str = "cancelled"
) -> dict[str, Any]:
    """Cancela la ejecución y todas sus subejecuciones con sus pasos abiertos. Un paso en curso
    pierde su arrendamiento: quien lo ejecuta no podrá cerrarlo (`LeaseLostError`)."""
    run = _run_row(db, run_id, organization_id)
    if TaskStatus(run["status"]) in TERMINAL_STATUSES:
        raise RunError("La ejecución ya terminó")
    for rid in _descendants(db, run_id):
        child = _run_row(db, rid)
        if TaskStatus(child["status"]) in TERMINAL_STATUSES:
            continue
        _cancel_open_steps(db, rid)
        _set_run_status(db, rid, TaskStatus.CANCELLED, error_kind=reason[:64])
        append_message(
            db,
            organization_id=organization_id,
            run_id=rid,
            sender=ORCHESTRATOR,
            recipient=_agent_ref(child),
            kind="cancel",
            payload={"reason": reason[:64]},
        )
    return get_run(db, organization_id, run_id)


def expire_deadlines(db: sqlite3.Connection, now: int | None = None) -> int:
    """Cancela las ejecuciones activas cuyo plazo venció, con sus subejecuciones."""
    now = now_ms() if now is None else now
    rows = db.execute(
        "SELECT id, organization_id FROM agent_runs WHERE status IN"
        " ('pending', 'running', 'waiting', 'blocked') AND deadline_at <= ?"
        " ORDER BY created_at",
        (now,),
    ).fetchall()
    cancelled = 0
    for r in rows:  # una ejecución padre ya cancela a sus hijas: se saltan
        if TaskStatus(_run_row(db, r["id"])["status"]) not in TERMINAL_STATUSES:
            cancel_run(db, r["organization_id"], r["id"], reason="deadline")
            cancelled += 1
    return cancelled


def resolve_blocked(
    db: sqlite3.Connection, organization_id: str, run_id: str, *, action: str
) -> dict[str, Any]:
    """Decisión humana sobre una ejecución bloqueada: `retry` concede un intento más a sus pasos
    bloqueados; `fail` la da por fallida."""
    run = _run_row(db, run_id, organization_id)
    if run["status"] != "blocked":
        raise RunError("La ejecución no está bloqueada")
    if action == "fail":
        _cancel_open_steps(db, run_id)
        _set_run_status(db, run_id, TaskStatus.FAILED, error_kind="failed_by_user")
    elif action == "retry":
        db.execute(
            "UPDATE agent_run_steps SET status = 'pending', attempt = attempt + 1,"
            " max_attempts = MIN(10, MAX(max_attempts, attempt + 1)), finished_at = NULL"
            " WHERE run_id = ? AND status = 'blocked' AND attempt < 10",
            (run_id,),
        )
        if db.execute(
            "SELECT 1 FROM agent_run_steps WHERE run_id = ? AND status = 'blocked'", (run_id,)
        ).fetchone():
            raise RunError("Un paso agotó el máximo de 10 intentos")
        _set_run_status(db, run_id, TaskStatus.PENDING)
    else:
        raise RunError("Acción no válida")
    return get_run(db, organization_id, run_id)
