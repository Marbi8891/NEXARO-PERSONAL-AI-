"""Integración con Python Learning Dashboard (ADR-0054, ADR-0055).

Interruptor y resumen de operación para el panel de administración. Todo se deriva de lo que
NEXARO ya registra sin texto de conversaciones:

- `model_usage` de las claves marcadas `integration = 'pld'`: modelo, estado, tokens, latencia y
  tipo de error;
- `audit_events` con `api.prompt_blocked`: bloqueos de NEXARO SENTINEL.

Son unas pocas consultas agregadas, sin una consulta por clave ni por modelo.
"""

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

PLD = "pld"
PLD_NAME = "Python Learning Dashboard"
_SETTING = "integration_pld_enabled"
PROMPT_BLOCKED = "api.prompt_blocked"


def is_pld_enabled(db: sqlite3.Connection) -> bool:
    """Activada salvo que un administrador la desactive (sin fila = activada: las claves de PLD
    ya son una decisión explícita)."""
    row = db.execute("SELECT value FROM app_settings WHERE key = ?", (_SETTING,)).fetchone()
    return row is None or row["value"] != "0"


def set_pld_enabled(db: sqlite3.Connection, enabled: bool) -> None:
    if not isinstance(enabled, bool):
        raise ValueError("El estado de la integración debe ser booleano")
    db.execute(
        """
        INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (_SETTING, "1" if enabled else "0"),
    )


def pld_overview(db: sqlite3.Connection, days: int) -> dict[str, Any]:
    """Estado y métricas agregadas de la integración en los últimos `days` días."""
    since_usage = f"-{int(days)} days"
    keys = [
        dict(row)
        for row in db.execute(
            """
            SELECT k.id, k.name, k.prefix, k.organization_id, o.name AS organization,
                   k.created_at, k.expires_at, k.last_used_at, k.revoked_at,
                   CASE WHEN k.revoked_at IS NOT NULL THEN 'revoked'
                        WHEN k.expires_at IS NOT NULL
                             AND k.expires_at <= strftime('%Y-%m-%d %H:%M:%S', 'now')
                        THEN 'expired'
                        ELSE 'active' END AS status
            FROM api_keys k JOIN organizations o ON o.id = k.organization_id
            WHERE k.integration = ?
            ORDER BY k.created_at DESC
            """,
            (PLD,),
        )
    ]
    # Una sola pasada por model_usage para los totales; las demás agrupan por modelo, tipo de
    # error y día sobre el mismo filtro (índice por fecha + subconsulta de claves de PLD).
    window = """
        FROM model_usage
        WHERE api_key_id IN (SELECT id FROM api_keys WHERE integration = ?)
          AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
    """
    params = (PLD, since_usage)
    totals = dict(
        db.execute(
            f"""
            SELECT COUNT(*) AS requests,
                   COALESCE(SUM(status = 'ok'), 0) AS ok,
                   COALESCE(SUM(status = 'error'), 0) AS errors,
                   COALESCE(SUM(status = 'denied'), 0) AS denied,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   AVG(CASE WHEN status = 'ok' THEN latency_ms END) AS avg_latency_ms,
                   MAX(CASE WHEN status = 'ok' THEN latency_ms END) AS max_latency_ms,
                   MAX(CASE WHEN status = 'ok' THEN created_at END) AS last_ok_at,
                   MAX(CASE WHEN status != 'ok' THEN created_at END) AS last_error_at
            {window}
            """,  # nosec B608 - `window` es una constante
            params,
        ).fetchone()
    )
    for field in ("avg_latency_ms", "max_latency_ms"):
        if totals[field] is not None:
            totals[field] = round(totals[field], 1)
    # Estado de la última petición por orden de inserción: las fechas tienen resolución de
    # segundos y un acierto y un fallo en el mismo segundo empatarían.
    last = db.execute(
        f"SELECT status {window} ORDER BY id DESC LIMIT 1",  # nosec B608
        params,
    ).fetchone()
    totals["last_status"] = last["status"] if last else None
    attempts = totals["ok"] + totals["errors"]
    totals["error_rate"] = round(totals["errors"] * 100 / attempts, 1) if attempts else None
    models = [
        dict(row)
        for row in db.execute(
            f"""
            SELECT model, COUNT(*) AS requests,
                   COALESCE(SUM(status = 'ok'), 0) AS ok,
                   COALESCE(SUM(status != 'ok'), 0) AS failures,
                   ROUND(AVG(CASE WHEN status = 'ok' THEN latency_ms END), 1) AS avg_latency_ms,
                   COALESCE(SUM(input_tokens), 0) + COALESCE(SUM(output_tokens), 0) AS tokens
            {window}
            GROUP BY model ORDER BY requests DESC
            """,  # nosec B608
            params,
        )
    ]
    # Fallos y rechazos por motivo: cada modelo que falla antes de que responda el de respaldo
    # deja aquí su fila (`model_circuit_open`, `ProviderTimeoutError`...).
    failures = [
        dict(row)
        for row in db.execute(
            f"""
            SELECT status, COALESCE(error_kind, 'unknown') AS kind, COUNT(*) AS count
            {window} AND status != 'ok'
            GROUP BY status, kind ORDER BY count DESC
            """,  # nosec B608
            params,
        )
    ]
    daily = [
        dict(row)
        for row in db.execute(
            f"""
            SELECT date(created_at) AS day, COUNT(*) AS requests,
                   COALESCE(SUM(status != 'ok'), 0) AS failures
            {window}
            GROUP BY day ORDER BY day
            """,  # nosec B608
            params,
        )
    ]
    since_audit = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat(
        timespec="seconds"
    )
    blocked = db.execute(
        """
        SELECT COUNT(*) AS total FROM audit_events
        WHERE action = ? AND occurred_at >= ?
          AND target_type = 'api_key'
          AND target_id IN (SELECT id FROM api_keys WHERE integration = ?)
        """,
        (PROMPT_BLOCKED, since_audit, PLD),
    ).fetchone()["total"]
    active = [key for key in keys if key["status"] == "active"]
    return {
        "integration": PLD,
        "name": PLD_NAME,
        "enabled": is_pld_enabled(db),
        "days": int(days),
        "connection": _connection(active, totals),
        "keys": keys,
        "totals": {**totals, "prompts_blocked": blocked},
        "models": models,
        "failures": failures,
        "daily": daily,
    }


def _connection(active: list[dict[str, Any]], totals: dict[str, Any]) -> str:
    """Estado legible para el administrador, sin entrar en el servidor:
    - `no_key`: no hay ninguna clave activa de PLD;
    - `idle`: hay clave y no hay uso en el periodo;
    - `failing`: lo último que pasó fue un fallo;
    - `ok`: la última respuesta fue correcta."""
    if not active:
        return "no_key"
    if not totals["requests"]:
        return "idle"
    return "ok" if totals["last_status"] == "ok" else "failing"
