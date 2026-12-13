"""Alertas del Control Center (ADR-0052) sobre métricas y estados reales.

- Severidad: info, warning o critical.
- Una sola alerta viva por (regla, objetivo); la deduplicación la garantiza un índice único en la
  base. Mientras la condición persiste se actualizan last_seen, el valor y las ocurrencias.
- Se resuelve sola cuando la condición desaparece; las reglas numéricas usan una histéresis del
  10 % para no abrir y cerrar sin parar alrededor del umbral.
- Reconocer una alerta no la cierra; si empeora (warning a critical) vuelve a quedar abierta.
"""

from __future__ import annotations

import sqlite3
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from nexaro_core.database import Database, begin_write

SEVERITY_ORDER = {"info": 0, "warning": 1, "critical": 2}
HYSTERESIS = 0.9


@dataclass(frozen=True)
class Threshold:
    key: str
    label: str
    unit: str
    warning: float
    critical: float


# Valores por defecto; el administrador puede cambiarlos (tabla control_thresholds).
DEFAULT_THRESHOLDS = {
    t.key: t
    for t in (
        Threshold("cpu_percent", "CPU del backend", "%", 80, 95),
        Threshold("memory_percent", "Memoria del backend", "%", 85, 95),
        Threshold("disk_percent", "Disco de datos", "%", 85, 95),
        Threshold("latency_p95_ms", "Latencia API p95", "ms", 2000, 5000),
        Threshold("error_rate_5xx", "Errores 5xx", "%", 2, 10),
        Threshold("inference_failures", "Fallos de inferencia (15 min)", "fallos", 3, 10),
        # NEXARO IAM (ADR-0056): ataques de contraseña o de segundo factor.
        Threshold("iam_failed_logins", "Accesos fallidos (15 min)", "intentos", 10, 50),
        Threshold("iam_lockouts", "Bloqueos de cuenta (15 min)", "bloqueos", 1, 5),
    )
}


@dataclass(frozen=True)
class Finding:
    """Una condición evaluada ahora. severity=None: la condición no se cumple."""

    rule: str
    target: str
    severity: str | None
    message: str
    value: float | None = None
    clear_below: float | None = None  # para la histéresis de las reglas numéricas


def thresholds(database: Database) -> dict[str, dict[str, Any]]:
    with database.connect() as db:
        stored = {r["key"]: dict(r) for r in db.execute("SELECT * FROM control_thresholds")}
    result = {}
    for key, default in DEFAULT_THRESHOLDS.items():
        row = stored.get(key)
        result[key] = {
            "key": key,
            "label": default.label,
            "unit": default.unit,
            "warning": row["warning"] if row else default.warning,
            "critical": row["critical"] if row else default.critical,
            "default_warning": default.warning,
            "default_critical": default.critical,
            "updated_at": row["updated_at"] if row else None,
        }
    return result


def set_threshold(
    database: Database, key: str, warning: float, critical: float, user_id: str
) -> None:
    if key not in DEFAULT_THRESHOLDS:
        raise KeyError(key)
    if not 0 <= warning <= critical:
        raise ValueError("Se necesita 0 <= advertencia <= crítico")
    with database.connect() as db:
        begin_write(db)
        db.execute(
            "INSERT INTO control_thresholds (key, warning, critical, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(key) DO UPDATE SET warning = excluded.warning, "
            "critical = excluded.critical, updated_at = excluded.updated_at, "
            "updated_by = excluded.updated_by",
            (key, warning, critical, int(time.time()), user_id),
        )


def numeric(
    key: str, value: float | None, limits: dict[str, dict[str, Any]], target: str = ""
) -> Finding:
    limit = limits[key]
    label = limit["label"]
    if value is None:
        return Finding(key, target, None, f"{label}: sin dato")
    severity = (
        "critical"
        if value >= limit["critical"]
        else "warning"
        if value >= limit["warning"]
        else None
    )
    message = (
        f"{label}: {value:g} {limit['unit']} (umbral {limit['warning']:g}/{limit['critical']:g})"
    )
    return Finding(key, target, severity, message, value, limit["warning"] * HYSTERESIS)


def apply(
    database: Database, findings: Iterable[Finding], now: float | None = None
) -> dict[str, int]:
    """Abre, actualiza o resuelve alertas. Devuelve cuántas se abrieron, actualizaron y cerraron."""
    now_s = int(time.time() if now is None else now)
    stats = {"opened": 0, "updated": 0, "resolved": 0}
    with database.connect() as db:
        begin_write(db)
        for f in findings:
            active = db.execute(
                "SELECT id, severity, status FROM alerts "
                "WHERE rule = ? AND target = ? AND status <> 'resolved'",
                (f.rule, f.target),
            ).fetchone()
            if f.severity is None:
                still_high = (
                    active is not None
                    and f.value is not None
                    and f.clear_below is not None
                    and f.value >= f.clear_below
                )
                if active is not None and not still_high:
                    db.execute(
                        "UPDATE alerts SET status = 'resolved', resolved_at = ?, last_seen = ? "
                        "WHERE id = ?",
                        (now_s, now_s, active["id"]),
                    )
                    stats["resolved"] += 1
                continue
            if active is None:
                try:
                    db.execute(
                        "INSERT INTO alerts (id, rule, target, severity, status, message, value, "
                        "first_seen, last_seen) VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?)",
                        (
                            str(uuid.uuid4()),
                            f.rule,
                            f.target,
                            f.severity,
                            f.message,
                            f.value,
                            now_s,
                            now_s,
                        ),
                    )
                    stats["opened"] += 1
                except sqlite3.IntegrityError:  # otra evaluación la abrió a la vez
                    pass
                continue
            worse = SEVERITY_ORDER[f.severity] > SEVERITY_ORDER[active["severity"]]
            db.execute(
                "UPDATE alerts SET severity = ?, message = ?, value = ?, last_seen = ?, "
                "occurrences = occurrences + 1, "
                "status = CASE WHEN ? THEN 'open' ELSE status END, "
                "acknowledged_at = CASE WHEN ? THEN NULL ELSE acknowledged_at END, "
                "acknowledged_by = CASE WHEN ? THEN NULL ELSE acknowledged_by END "
                "WHERE id = ?",
                (f.severity, f.message, f.value, now_s, worse, worse, worse, active["id"]),
            )
            stats["updated"] += 1
    return stats


def acknowledge(database: Database, alert_id: str, user_id: str) -> bool:
    with database.connect() as db:
        begin_write(db)
        cursor = db.execute(
            "UPDATE alerts SET status = 'acknowledged', acknowledged_at = ?, acknowledged_by = ? "
            "WHERE id = ? AND status = 'open'",
            (int(time.time()), user_id, alert_id),
        )
        return cursor.rowcount == 1


def list_alerts(
    database: Database, status: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    query = "SELECT * FROM alerts"
    params: list[Any] = []
    if status == "active":
        query += " WHERE status <> 'resolved'"
    elif status in ("open", "acknowledged", "resolved"):
        query += " WHERE status = ?"
        params.append(status)
    query += " ORDER BY CASE status WHEN 'resolved' THEN 1 ELSE 0 END, last_seen DESC LIMIT ?"
    params.append(limit)
    with database.connect() as db:
        rows = [dict(r) for r in db.execute(query, params)]
    rank = SEVERITY_ORDER
    active = [r for r in rows if r["status"] != "resolved"]
    active.sort(key=lambda r: (-rank[r["severity"]], -r["last_seen"]))
    return active + [r for r in rows if r["status"] == "resolved"]
