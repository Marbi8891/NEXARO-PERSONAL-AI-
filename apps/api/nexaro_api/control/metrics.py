"""Histórico de métricas del Control Center (ADR-0052): una muestra cada CONTROL_SAMPLE_SECONDS.

Todas las cifras salen de fuentes reales del contenedor del backend (cgroups v2, `statvfs`) o de
contadores del propio proceso (RequestMetrics, ConcurrencyGuard). Si una fuente no existe (p. ej.
fuera de Linux) se guarda NULL: nunca se estima.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from nexaro_api import system_status
from nexaro_api.context import AppContext
from nexaro_core.database import Database, begin_write

CPU_STAT = Path("/sys/fs/cgroup/cpu.stat")
RANGES = {"1h": 3600, "6h": 6 * 3600, "24h": 86400, "7d": 7 * 86400}
MAX_POINTS = 300


def cpu_usage_usec(path: Path = CPU_STAT) -> int | None:
    try:
        for line in path.read_text(encoding="ascii").splitlines():
            if line.startswith("usage_usec "):
                return int(line.split()[1])
    except (OSError, ValueError):
        return None
    return None


class Sampler:
    """Toma muestras; la CPU es el uso real del cgroup entre dos muestras (no la carga media)."""

    def __init__(
        self, ctx: AppContext, cpu_reader: Callable[[], int | None] = cpu_usage_usec
    ) -> None:
        self._ctx = ctx
        self._cpu_reader = cpu_reader
        self._previous: tuple[float, int] | None = None

    def _cpu_percent(self, now: float, cpus: float | None) -> float | None:
        usage = self._cpu_reader()
        previous, self._previous = self._previous, (now, usage) if usage is not None else None
        if usage is None or previous is None or not cpus:
            return None
        elapsed = now - previous[0]
        if elapsed <= 0 or usage < previous[1]:
            return None
        percent = float(usage - previous[1]) / (elapsed * 1e6) / float(cpus) * 100
        return float(round(min(100.0, percent), 1))

    def sample(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        cpu = system_status._cpu()
        memory = system_status._memory()
        disk = system_status._disk(self._ctx.settings.database_path.parent)
        snapshot = self._ctx.metrics.snapshot()
        cpus = cpu["cpu_quota"] or cpu["cpus_visible"] or os.cpu_count()
        return {
            "ts": int(now),
            "cpu_percent": self._cpu_percent(now, cpus),
            "load_1m": cpu["load_1m"],
            "memory_percent": memory["percent"],
            "memory_bytes": memory["container_used_bytes"] or memory["process_rss_bytes"],
            "disk_percent": disk["percent_used"],
            "requests_total": snapshot["requests_total"],
            "errors_5xx": snapshot["requests_by_class"]["5xx"],
            "latency_p95_ms": snapshot["latency_ms"]["p95"],
            "generations_active": self._ctx.chat_guard.active(),
        }


COLUMNS = (
    "ts",
    "cpu_percent",
    "load_1m",
    "memory_percent",
    "memory_bytes",
    "disk_percent",
    "requests_total",
    "errors_5xx",
    "latency_p95_ms",
    "generations_active",
)


def store(database: Database, sample: dict[str, Any], retention_days: int) -> None:
    with database.connect() as db:
        begin_write(db)
        db.execute(
            f"INSERT OR REPLACE INTO metric_samples ({', '.join(COLUMNS)}) "  # noqa: S608
            f"VALUES ({', '.join('?' for _ in COLUMNS)})",
            [sample[c] for c in COLUMNS],
        )
        db.execute(
            "DELETE FROM metric_samples WHERE ts < ?",
            (sample["ts"] - retention_days * 86400,),
        )


def history(database: Database, range_key: str, now: float | None = None) -> dict[str, Any]:
    """Serie temporal reducida a como mucho MAX_POINTS puntos. Los contadores (peticiones, 5xx)
    se convierten en tasas por minuto entre muestras; si el proceso se reinició (el contador baja),
    ese tramo cuenta desde cero en lugar de dar un valor negativo."""
    seconds = RANGES[range_key]
    now = time.time() if now is None else now
    with database.connect() as db:
        rows = [
            dict(r)
            for r in db.execute(
                # COLUMNS es una tupla constante del módulo: no entra nada del usuario.
                f"SELECT {', '.join(COLUMNS)} FROM metric_samples "  # noqa: S608  # nosec B608
                "WHERE ts >= ? ORDER BY ts",
                (int(now) - seconds,),
            )
        ]
    points: list[dict[str, Any]] = []
    previous_rows: list[dict[str, Any] | None] = [None, *rows[:-1]] if rows else []
    for prev, row in zip(previous_rows, rows, strict=True):
        point = {k: row[k] for k in COLUMNS if k not in ("requests_total", "errors_5xx")}
        if prev is not None and row["ts"] > prev["ts"]:
            minutes = (row["ts"] - prev["ts"]) / 60
            req = row["requests_total"] - prev["requests_total"]
            err = row["errors_5xx"] - prev["errors_5xx"]
            req = row["requests_total"] if req < 0 else req
            err = row["errors_5xx"] if err < 0 else err
            point["requests_per_min"] = round(req / minutes, 2)
            point["error_rate_5xx"] = round(err * 100 / req, 2) if req else 0.0
        else:
            point["requests_per_min"] = None
            point["error_rate_5xx"] = None
        points.append(point)
    if len(points) > MAX_POINTS:
        step = len(points) / MAX_POINTS
        points = [points[int(i * step)] for i in range(MAX_POINTS)]
    return {"range": range_key, "points": points}
