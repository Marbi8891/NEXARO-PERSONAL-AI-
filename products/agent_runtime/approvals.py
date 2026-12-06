"""Motor de aprobaciones del runtime de agentes (APEX M2).

Una operación sensible de un agente (escribir en el repositorio, ejecutar tests, abrir una PR...)
solo se ejecuta con una aprobación que:

- **pide** el sistema en nombre de un usuario y sobre un proyecto suyo (`request_approval`);
- **decide** una persona con sesión de navegador, la propietaria (`decide`). Una bandera
  `approved=true` enviada por un cliente no significa nada: no existe ese campo;
- **consume** el servidor justo antes de ejecutar (`consume`), una sola vez, antes de caducar y
  solo si la operación presentada es EXACTAMENTE la aprobada: mismo usuario, proyecto,
  herramienta, operación y parámetros. Se compara el digest SHA-256 de su forma canónica, en
  tiempo constante. El paso a `used` es un UPDATE condicional atómico: dos consumos
  simultáneos no pueden ganar los dos (protección frente a replay).

Por defecto se deniega: sin aprobación, con una ajena, caducada, rechazada, ya usada o con
cualquier parámetro distinto, `consume` lanza `ApprovalDenied`. La base de datos impide además
cambiar la operación de una aprobación ya creada (trigger de la migración 0023).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

Status = Literal["pending", "approved", "rejected", "used", "expired"]
DEFAULT_TTL_SECONDS = 600
MAX_TTL_SECONDS = 24 * 3600
MAX_PARAMS_BYTES = 16 * 1024
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


class ApprovalError(Exception):
    """Error base (mensaje apto para el usuario)."""


class ApprovalNotFound(ApprovalError):
    """No existe o no es del usuario (indistinguible a propósito)."""


class ApprovalStateError(ApprovalError):
    """No se puede decidir: ya decidida o caducada."""


class ApprovalDenied(ApprovalError):
    """No hay una aprobación válida para exactamente esta operación."""


class ApprovalValidationError(ApprovalError, ValueError):
    """Herramienta, operación o parámetros no válidos."""


@dataclass(frozen=True)
class Operation:
    """Lo que se aprueba. `params` se guarda y compara en forma canónica."""

    user_id: str
    project_id: str
    tool: str
    operation: str
    params: Mapping[str, Any]


def canonical_params(params: Mapping[str, Any]) -> str:
    """JSON canónico: claves ordenadas, sin espacios, UTF-8, sin NaN ni infinitos."""
    if not isinstance(params, Mapping):
        raise ApprovalValidationError("Los parámetros deben ser un objeto")
    try:
        text = json.dumps(
            params, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        )
    except (TypeError, ValueError):
        raise ApprovalValidationError("Parámetros no serializables") from None
    if len(text.encode("utf-8")) > MAX_PARAMS_BYTES:
        raise ApprovalValidationError("Parámetros demasiado grandes")
    return text


def digest(approval_id: str, op: Operation) -> str:
    """SHA-256 de la operación completa y del id de la aprobación (cada aprobación es única)."""
    for value, field in ((op.tool, "herramienta"), (op.operation, "operación")):
        if not _NAME.match(value):
            raise ApprovalValidationError(f"Nombre de {field} no válido")
    payload = json.dumps(
        [
            "nexaro.approval.v1",
            approval_id,
            op.user_id,
            op.project_id,
            op.tool,
            op.operation,
            canonical_params(op.params),
        ],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["params"] = json.loads(data["params"])
    return data


def _expire(db: sqlite3.Connection, now: int) -> None:
    db.execute(
        "UPDATE agent_approvals SET status = 'expired' "
        "WHERE status IN ('pending', 'approved') AND expires_at <= ?",
        (now,),
    )


Clock = Callable[[], float]


def request_approval(
    db: sqlite3.Connection,
    op: Operation,
    *,
    ttl_seconds: int = DEFAULT_TTL_SECONDS,
    clock: Clock = time.time,
) -> dict[str, Any]:
    """Crea una aprobación PENDIENTE. El proyecto debe ser del usuario (lo garantiza también un
    trigger). Devuelve el registro, con su id y su digest."""
    if not 1 <= ttl_seconds <= MAX_TTL_SECONDS:
        raise ApprovalValidationError("Caducidad fuera de rango")
    approval_id = str(uuid.uuid4())
    value = digest(approval_id, op)
    now = int(clock())
    try:
        db.execute(
            "INSERT INTO agent_approvals (id, requester_user_id, project_id, tool, operation, "
            "params, digest, status, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)",
            (
                approval_id,
                op.user_id,
                op.project_id,
                op.tool,
                op.operation,
                canonical_params(op.params),
                value,
                now,
                now + ttl_seconds,
            ),
        )
    except sqlite3.IntegrityError:
        # Proyecto ajeno o inexistente: igual que «no encontrado».
        raise ApprovalNotFound("Proyecto no encontrado") from None
    return get_approval(db, op.user_id, approval_id, clock=clock)


def get_approval(
    db: sqlite3.Connection, user_id: str, approval_id: str, *, clock: Clock = time.time
) -> dict[str, Any]:
    _expire(db, int(clock()))
    row = db.execute(
        "SELECT * FROM agent_approvals WHERE id = ? AND requester_user_id = ?",
        (approval_id, user_id),
    ).fetchone()
    if row is None:
        raise ApprovalNotFound("Aprobación no encontrada")
    return _row(row)


def list_approvals(
    db: sqlite3.Connection,
    user_id: str,
    *,
    status: Status | None = None,
    limit: int = 100,
    clock: Clock = time.time,
) -> list[dict[str, Any]]:
    _expire(db, int(clock()))
    sql = "SELECT * FROM agent_approvals WHERE requester_user_id = ?"
    args: list[Any] = [user_id]
    if status is not None:
        sql += " AND status = ?"
        args.append(status)
    sql += " ORDER BY created_at DESC, id LIMIT ?"
    args.append(max(1, min(limit, 500)))
    return [_row(r) for r in db.execute(sql, args)]


def decide(
    db: sqlite3.Connection,
    user_id: str,
    approval_id: str,
    *,
    approve: bool,
    clock: Clock = time.time,
) -> dict[str, Any]:
    """Aprueba o rechaza una aprobación pendiente propia. Solo una vez; nunca si ha caducado."""
    now = int(clock())
    _expire(db, now)
    cursor = db.execute(
        "UPDATE agent_approvals SET status = ?, decided_at = ?, decided_by = ? "
        "WHERE id = ? AND requester_user_id = ? AND status = 'pending' AND expires_at > ?",
        ("approved" if approve else "rejected", now, user_id, approval_id, user_id, now),
    )
    if cursor.rowcount != 1:
        current = get_approval(db, user_id, approval_id, clock=clock)  # 404 si no es suya
        raise ApprovalStateError(f"La aprobación no está pendiente (estado: {current['status']})")
    return get_approval(db, user_id, approval_id, clock=clock)


def consume(
    db: sqlite3.Connection, approval_id: str, op: Operation, *, clock: Clock = time.time
) -> dict[str, Any]:
    """Marca la aprobación como usada si y solo si autoriza EXACTAMENTE `op` ahora. Llamar dentro
    de la misma transacción que registra la ejecución. Cualquier fallo es `ApprovalDenied`, sin
    revelar el motivo exacto al llamante (se registra en auditoría quien llame)."""
    try:
        expected = digest(approval_id, op)
    except ApprovalValidationError:
        raise ApprovalDenied("Operación no aprobada") from None
    now = int(clock())
    row = db.execute(
        "SELECT digest FROM agent_approvals WHERE id = ? AND requester_user_id = ?",
        (approval_id, op.user_id),
    ).fetchone()
    if row is None or not hmac.compare_digest(row["digest"], expected):
        raise ApprovalDenied("Operación no aprobada")
    cursor = db.execute(
        "UPDATE agent_approvals SET status = 'used', used_at = ? "
        "WHERE id = ? AND requester_user_id = ? AND project_id = ? AND digest = ? "
        "AND status = 'approved' AND expires_at > ?",
        (now, approval_id, op.user_id, op.project_id, expected, now),
    )
    if cursor.rowcount != 1:
        raise ApprovalDenied("Operación no aprobada")
    return get_approval(db, op.user_id, approval_id, clock=clock)
