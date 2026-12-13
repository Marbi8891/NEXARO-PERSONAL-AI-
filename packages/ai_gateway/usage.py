"""Registro de uso de modelos (tabla `model_usage`). Nunca guarda el contenido de los mensajes."""

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from ai_gateway.schemas import InferenceMetrics
from nexaro_core.database import Database, begin_write

Status = Literal["ok", "error", "denied"]


@dataclass(frozen=True)
class ModelPrice:
    """USD por 1.000 tokens."""

    input_per_1k: float
    output_per_1k: float


def estimate_cost(
    price: ModelPrice, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    """None si faltan tokens: un coste desconocido no se inventa."""
    if input_tokens is None or output_tokens is None:
        return None
    return input_tokens / 1000 * price.input_per_1k + output_tokens / 1000 * price.output_per_1k


def init_usage_schema(db: sqlite3.Connection) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS model_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
            user_id TEXT,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('ok', 'error', 'denied')),
            input_tokens INTEGER,
            output_tokens INTEGER,
            latency_ms REAL,
            cost_usd REAL,
            error_kind TEXT
        )
        """
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_model_usage_created ON model_usage (created_at)")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_model_usage_user ON model_usage (user_id, created_at)"
    )

    # Reservas activas: no caducan automáticamente. Si el proceso cae tras invocar un proveedor,
    # la reserva se conserva y bloquea gasto adicional hasta reconciliación operativa manual.
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS model_usage_budget_reservations (
            id TEXT PRIMARY KEY,
            month_key TEXT NOT NULL CHECK (length(month_key) = 7),
            reserved_usd REAL NOT NULL CHECK (reserved_usd > 0),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
        )
        """
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_model_usage_budget_month "
        "ON model_usage_budget_reservations (month_key)"
    )


class UsageStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def reserve_month_budget(self, *, budget_usd: float, reserved_usd: float) -> str | None:
        """Reserva gasto de forma transaccional antes de invocar un proveedor cloud.

        SQLite BEGIN IMMEDIATE serializa las reservas concurrentes. Una reserva no caduca
        automáticamente: ante una caída tras el envío de la petición, es más seguro bloquear
        gasto futuro que liberar un importe que quizá se haya facturado.
        """
        if budget_usd <= 0 or reserved_usd <= 0:
            return None
        now = datetime.now(timezone.utc)
        month_key = now.strftime("%Y-%m")
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        reservation_id = uuid.uuid4().hex
        with self._database.connect() as db:
            begin_write(db)
            spent = db.execute(
                """
                SELECT COALESCE(SUM(cost_usd), 0.0) AS total
                FROM model_usage
                WHERE created_at >= ?
                """,
                (month_start,),
            ).fetchone()["total"]
            reserved = db.execute(
                """
                SELECT COALESCE(SUM(reserved_usd), 0.0) AS total
                FROM model_usage_budget_reservations
                WHERE month_key = ?
                """,
                (month_key,),
            ).fetchone()["total"]
            if float(spent) + float(reserved) + reserved_usd > budget_usd + 1e-9:
                return None
            db.execute(
                """
                INSERT INTO model_usage_budget_reservations (id, month_key, reserved_usd)
                VALUES (?, ?, ?)
                """,
                (reservation_id, month_key, reserved_usd),
            )
        return reservation_id

    def record(
        self,
        *,
        user_id: str | None,
        provider: str,
        model: str,
        status: Status,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        latency_ms: float | None = None,
        cost_usd: float | None = None,
        error_kind: str | None = None,
        organization_id: str | None = None,
        api_key_id: str | None = None,
        metrics: InferenceMetrics | None = None,
        experience: str | None = None,
        agent: str | None = None,
        project_id: str | None = None,
        reservation_id: str | None = None,
        reserved_cost_usd: float | None = None,
    ) -> None:
        # Si la respuesta no aporta uso medible, el presupuesto contabiliza el máximo reservado.
        # En errores también se consume la reserva: un timeout no garantiza que el proveedor no
        # haya procesado ni facturado la solicitud.
        effective_cost = cost_usd
        if reservation_id is not None and (
            status != "ok" or effective_cost is None or reserved_cost_usd is None
        ):
            effective_cost = reserved_cost_usd
        columns = {
            "user_id": user_id, "provider": provider, "model": model, "status": status,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "latency_ms": latency_ms, "cost_usd": effective_cost, "error_kind": error_kind,
        }  # fmt: skip
        # Las columnas de organización y clave las añade la migración 3: solo con valor.
        if organization_id is not None:
            columns["organization_id"] = organization_id
        if api_key_id is not None:
            columns["api_key_id"] = api_key_id
        # Columnas de la migración 16 (atribución, ADR-0029): solo con valor.
        attribution = {"experience": experience, "agent": agent, "project_id": project_id}
        columns.update({k: v for k, v in attribution.items() if v is not None})
        if metrics is not None:  # columnas de la migración 6
            columns.update(
                ttft_ms=metrics.ttft_ms,
                load_ms=metrics.load_ms,
                prompt_eval_ms=metrics.prompt_eval_ms,
                generation_ms=metrics.generation_ms,
            )
        marks = ", ".join("?" for _ in columns)
        with self._database.connect() as db:
            if reservation_id is not None:
                begin_write(db)
            db.execute(
                f"INSERT INTO model_usage ({', '.join(columns)}) VALUES ({marks})",  # noqa: S608  # nosec B608 - huecos fijos, ver tests/security/test_sql_injection.py
                tuple(columns.values()),
            )
            if reservation_id is not None:
                deleted = db.execute(
                    "DELETE FROM model_usage_budget_reservations WHERE id = ?",
                    (reservation_id,),
                )
                if deleted.rowcount != 1:
                    raise RuntimeError("La reserva de presupuesto no existe; no se libera gasto")

    def month_cost_usd(self) -> float:
        with self._database.connect() as db:
            row = db.execute(
                """
                SELECT COALESCE(SUM(cost_usd), 0.0) AS total FROM model_usage
                WHERE created_at >= strftime('%Y-%m-01T00:00:00Z', 'now')
                """
            ).fetchone()
        return float(row["total"])

    def summary(self, days: int = 30) -> list[dict[str, Any]]:
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT provider, model, status, COUNT(*) AS requests,
                       COALESCE(SUM(input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       SUM(cost_usd) AS cost_usd
                FROM model_usage
                WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                GROUP BY provider, model, status
                ORDER BY provider, model, status
                """,
                (f"-{int(days)} days",),
            ).fetchall()
        return [dict(row) for row in rows]

    def by_experience(self, days: int = 30) -> list[dict[str, Any]]:
        """Uso por experiencia y agente base (ADR-0029). `experience` NULL: llamadas anteriores a
        la migración 16 o sin atribuir; se devuelven como «sin atribuir», no se ocultan."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT COALESCE(experience, 'sin atribuir') AS experience,
                       COALESCE(agent, '') AS agent, COUNT(*) AS requests,
                       COALESCE(SUM(status != 'ok'), 0) AS errors,
                       COALESCE(SUM(input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(output_tokens), 0) AS output_tokens,
                       AVG(latency_ms) AS avg_latency_ms
                FROM model_usage
                WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                GROUP BY COALESCE(experience, 'sin atribuir'), COALESCE(agent, '')
                ORDER BY requests DESC
                """,
                (f"-{int(days)} days",),
            ).fetchall()
        return [
            {k: (round(v, 1) if isinstance(v, float) else v) for k, v in dict(row).items()}
            for row in rows
        ]

    def inference(self, days: int) -> list[dict[str, Any]]:
        """Rendimiento medio por modelo (solo peticiones correctas con métricas): TTFT, carga y
        tokens/s. Medias, no medianas: SQLite no tiene mediana; sirven para ver tendencias."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT provider, model, COUNT(*) AS requests,
                       AVG(ttft_ms) AS avg_ttft_ms, AVG(load_ms) AS avg_load_ms,
                       AVG(prompt_eval_ms) AS avg_prompt_eval_ms,
                       AVG(latency_ms) AS avg_total_ms,
                       AVG(CASE WHEN generation_ms > 0 THEN output_tokens * 1000.0 / generation_ms
                           END) AS avg_tokens_per_second,
                       SUM(load_ms > 1000) AS cold_loads
                FROM model_usage
                WHERE status = 'ok' AND ttft_ms IS NOT NULL
                  AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                GROUP BY provider, model
                ORDER BY provider, model
                """,
                (f"-{int(days)} days",),
            ).fetchall()
        return [
            {k: (round(v, 1) if isinstance(v, float) else v) for k, v in dict(row).items()}
            for row in rows
        ]

    def per_model(self, days: int) -> list[dict[str, Any]]:
        """Uso observado por modelo (registro de modelos, APEX A3): peticiones, errores por tipo
        de fallo del proveedor, latencia media de las correctas y última vez usado. Solo lo que
        se ha medido; un modelo sin uso no aparece."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT provider, model, COUNT(*) AS requests,
                       SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok,
                       SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors,
                       SUM(CASE WHEN status = 'denied' THEN 1 ELSE 0 END) AS denied,
                       AVG(CASE WHEN status = 'ok' THEN latency_ms END) AS avg_latency_ms,
                       AVG(CASE WHEN status = 'ok' THEN ttft_ms END) AS avg_ttft_ms,
                       AVG(CASE WHEN status = 'ok' AND generation_ms > 0
                           THEN output_tokens * 1000.0 / generation_ms END)
                           AS avg_tokens_per_second,
                       COUNT(CASE WHEN status = 'ok' THEN latency_ms END) AS latency_samples,
                       COUNT(CASE WHEN status = 'ok' AND generation_ms > 0
                           THEN output_tokens * 1000.0 / generation_ms END) AS tps_samples,
                       MAX(created_at) AS last_used_at
                FROM model_usage
                WHERE created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                GROUP BY provider, model
                ORDER BY provider, model
                """,
                (f"-{int(days)} days",),
            ).fetchall()
        result = []
        for row in rows:
            item = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in dict(row).items()}
            attempts = (item["ok"] or 0) + (item["errors"] or 0)
            # Los «denied» (política o presupuesto) no son fallos del modelo.
            item["error_rate"] = round(item["errors"] * 100 / attempts, 1) if attempts else None
            result.append(item)
        return result

    def daily(self, days: int) -> list[dict[str, Any]]:
        """Peticiones y errores por día en los últimos `days` días (sin rellenar huecos)."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT date(created_at) AS day, COUNT(*) AS requests,
                       COALESCE(SUM(status != 'ok'), 0) AS errors
                FROM model_usage
                WHERE created_at >= strftime('%Y-%m-%dT00:00:00Z', 'now', ?)
                GROUP BY day
                """,
                (f"-{int(days) - 1} days",),
            ).fetchall()
        return [dict(row) for row in rows]

    def by_api_key(self, organization_id: str, days: int) -> list[dict[str, Any]]:
        """Uso de la organización por clave de API en los últimos `days` días (una consulta)."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT u.api_key_id AS key_id, k.name, k.prefix, COUNT(*) AS requests,
                       COALESCE(SUM(u.status != 'ok'), 0) AS errors,
                       COALESCE(SUM(u.input_tokens), 0) AS input_tokens,
                       COALESCE(SUM(u.output_tokens), 0) AS output_tokens,
                       COALESCE(SUM(u.cost_usd), 0.0) AS cost_usd
                FROM model_usage u LEFT JOIN api_keys k ON k.id = u.api_key_id
                WHERE u.organization_id = ?
                  AND u.created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                GROUP BY u.api_key_id
                ORDER BY requests DESC
                """,
                (organization_id, f"-{int(days)} days"),
            ).fetchall()
        return [dict(row) for row in rows]
