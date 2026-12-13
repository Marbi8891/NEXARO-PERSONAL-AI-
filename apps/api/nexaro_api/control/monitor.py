"""Bucle de supervisión del Control Center: muestra, servicios y alertas cada N segundos.

Se arranca en el `lifespan` del backend si CONTROL_SAMPLE_SECONDS > 0. Una vuelta que falla se
registra y no detiene el bucle. Coste por vuelta: una fila en `metric_samples`, una lectura de
cgroups, una consulta corta a la base, una a Ollama (`/api/tags` o readiness) y, si están
activos, una a cada socket (ejecutor y controller); con el intervalo por defecto (60 s) es
despreciable en el T480.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from typing import Any

from nexaro_api import system_status
from nexaro_api.context import AppContext
from nexaro_api.control import alerts, metrics, network, services
from nexaro_core.identity.admin_iam import iam_alert_counts

logger = logging.getLogger("nexaro.control")

BACKUP_SEVERITY = {
    "failed": "critical",
    "stale": "warning",
    "never": "info",
    "unreadable": "warning",
}


def inference_failures(ctx: AppContext, minutes: int = 15) -> int | None:
    try:
        with ctx.database.connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM model_usage WHERE status <> 'ok' "
                "AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                (f"-{int(minutes)} minutes",),
            ).fetchone()
    except sqlite3.Error:
        return None
    return int(row["n"])


def iam_findings(ctx: AppContext, limits: dict[str, dict[str, Any]]) -> list[alerts.Finding]:
    """Alertas de identidad (ADR-0056) a partir de la auditoría. Sin correos ni IPs en el texto."""
    try:
        with ctx.database.connect() as db:
            counts = iam_alert_counts(db)
    except sqlite3.Error:
        return []  # base sin IAM todavía: ni abre ni cierra
    admins = counts["admins_without_mfa"]
    recoveries = counts["recoveries"]
    required = ctx.settings.iam_mfa_required_for_admins
    return [
        alerts.numeric("iam_failed_logins", counts["failures"], limits),
        alerts.numeric("iam_lockouts", counts["lockouts"], limits),
        alerts.Finding(
            "iam_admin_without_mfa",
            "",
            # Con el MFA obligatorio ese admin no puede hacer nada hasta darlo de alta: aviso.
            # Sin él, entra solo con contraseña: crítico.
            ("warning" if required else "critical") if admins else None,
            f"{admins} administrador(es) sin segundo factor"
            + ("" if required else " y MFA de administradores desactivado"),
            admins,
        ),
        alerts.Finding(
            "iam_account_recovery",
            "",
            "warning" if recoveries else None,
            f"{recoveries} recuperación(es) de cuenta en 24 h (MFA restablecido, consola o "
            "código de recuperación). Revisa la auditoría.",
            recoveries,
        ),
    ]


def findings(
    ctx: AppContext,
    sample: dict[str, Any],
    previous: dict[str, Any] | None,
    entries: list[dict[str, Any]],
) -> list[alerts.Finding]:
    limits = alerts.thresholds(ctx.database)
    result = [
        alerts.numeric("cpu_percent", sample["cpu_percent"], limits),
        alerts.numeric("memory_percent", sample["memory_percent"], limits),
        alerts.numeric("disk_percent", sample["disk_percent"], limits),
        alerts.numeric("latency_p95_ms", sample["latency_p95_ms"], limits),
        alerts.numeric("inference_failures", inference_failures(ctx), limits),
        *iam_findings(ctx, limits),
    ]
    # Tasa de 5xx en el intervalo; con menos de 20 peticiones no es significativa.
    rate = None
    if previous is not None:
        requests = sample["requests_total"] - previous["requests_total"]
        errors = sample["errors_5xx"] - previous["errors_5xx"]
        if requests >= 20 and errors >= 0:
            rate = round(errors * 100 / requests, 1)
    result.append(alerts.numeric("error_rate_5xx", rate, limits))
    for entry in entries:
        if entry["status"] == "unknown":
            continue  # arrancando: ni abre ni cierra
        message = f"{entry['label']}: {entry['detail']}"
        down, degraded = entry["status"] == "down", entry["status"] == "degraded"
        result.append(
            alerts.Finding(
                "service_unavailable", entry["name"], "critical" if down else None, message
            )
        )
        result.append(
            alerts.Finding(
                "service_degraded", entry["name"], "warning" if degraded else None, message
            )
        )
    backup = system_status._backups(ctx)
    result.append(
        alerts.Finding(
            "backup",
            "",
            BACKUP_SEVERITY.get(backup["status"]),
            {
                "failed": f"El último backup falló: {backup.get('error') or 'sin detalle'}",
                "stale": f"El último backup tiene {backup.get('age_hours')} h",
                "never": "No hay constancia de ningún backup",
                "unreadable": "No se puede leer el estado del último backup",
            }.get(backup["status"], "Backup al día"),
        )
    )
    # Red privada (ADR-0053): solo si está configurada; sin datos frescos solo cuenta el agente.
    snapshot = network.load(ctx.settings.network_status_path, ctx.settings.network_stale_seconds)
    for rule, severity, message in network.findings(snapshot, ctx.settings):
        result.append(alerts.Finding(rule, "", severity, message))
    return result


class Monitor:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.sampler = metrics.Sampler(ctx)
        self.previous: dict[str, Any] | None = None
        self.last_tick: dict[str, Any] | None = None

    async def tick(self) -> dict[str, Any]:
        ctx = self.ctx
        sample = self.sampler.sample()
        await asyncio.to_thread(
            metrics.store, ctx.database, sample, ctx.settings.control_retention_days
        )
        entries = await services.collect(ctx)
        changes = await asyncio.to_thread(services.record_transitions, ctx.database, entries)
        stats = await asyncio.to_thread(
            alerts.apply, ctx.database, findings(ctx, sample, self.previous, entries)
        )
        self.previous = sample
        self.last_tick = {"ts": sample["ts"], "changes": changes, "alerts": stats}
        for change in changes:
            logger.warning(
                "servicio %s: %s -> %s", change["service"], change["previous"], change["status"]
            )
        return self.last_tick

    async def run(self, interval: float) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Fallo en la vuelta de supervisión del Control Center")
            await asyncio.sleep(interval)
