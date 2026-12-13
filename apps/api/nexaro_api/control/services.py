"""Inventario y estado de los servicios de NEXARO (Control Center, módulo Infraestructura).

Cada comprobación mide su tiempo de respuesta y no propaga excepciones: un servicio caído es un
estado, no un error del endpoint. Los cambios de estado quedan en `service_events`, que es el
historial que muestra la interfaz y lo que usan las alertas de «servicio no disponible».
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from nexaro_api import system_status
from nexaro_api.context import AppContext
from nexaro_core.database import Database, begin_write
from products.agent_runtime import executor_client

# Qué depende de qué (para la vista y para explicar una caída en cadena).
DEPENDS_ON = {
    "backend": ["database", "ollama"],
    "frontend": ["backend"],
    "database": [],
    "ollama": [],
    "executor": [],
    "controller": [],
}
LABELS = {
    "backend": "Backend API",
    "frontend": "Frontend",
    "database": "Base de datos",
    "ollama": "Ollama",
    "executor": "Ejecutor aislado",
    "controller": "Controller (supervisor)",
}
CONTROLLER_TIMEOUT = 5.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


async def _timed(check: Any) -> tuple[Any, float]:
    started = time.perf_counter()
    result = await check()
    return result, round((time.perf_counter() - started) * 1000, 1)


def controller_call(
    ctx: AppContext, payload: dict[str, Any], timeout: float = CONTROLLER_TIMEOUT
) -> dict[str, Any]:
    """Llamada bloqueante al controller por su socket (mismo protocolo que el ejecutor)."""
    return executor_client.call(ctx.settings.controller_socket, payload, timeout=timeout)


async def controller_status(ctx: AppContext) -> dict[str, Any] | None:
    """Estado de los contenedores según el controller; None si no está configurado o no responde."""
    if not ctx.settings.controller_socket:
        return None
    try:
        return await asyncio.to_thread(controller_call, ctx, {"op": "status"})
    except executor_client.ExecutorError:
        return None


async def collect(ctx: AppContext) -> list[dict[str, Any]]:
    settings = ctx.settings
    entries: list[dict[str, Any]] = []

    def add(
        name: str, status: str, detail: str | None, response_ms: float | None, **extra: Any
    ) -> None:
        entries.append(
            {
                "name": name,
                "label": LABELS.get(name, name),
                "status": status,  # ok | degraded | down | disabled | unknown
                "detail": detail,
                "response_ms": response_ms,
                "checked_at": _now(),
                "depends_on": DEPENDS_ON.get(name, []),
                **extra,
            }
        )

    add("backend", "ok", f"Entorno {settings.environment}", 0.0)
    index = settings.frontend_path / "index.html"
    add(
        "frontend",
        "ok" if index.is_file() else "down",
        "Servido por el backend" if index.is_file() else "No se encuentra index.html",
        0.0,
    )

    async def database_check() -> dict[str, Any]:
        return await asyncio.to_thread(system_status._database, ctx)

    database, ms = await _timed(database_check)
    db_status = {"ok": "ok", "degraded": "degraded"}.get(database["status"], "down")
    add(
        "database",
        db_status,
        f"Esquema v{database.get('schema_version')}, quick_check {database.get('quick_check')}"
        if database["status"] != "error"
        else f"Error: {database.get('error')}",
        ms,
    )

    async def ollama_check() -> tuple[bool, bool | None]:
        probe = getattr(ctx.provider, "readiness", None)
        if probe is not None:
            ready: tuple[bool, bool | None] = await probe()
            return ready
        return bool(await ctx.provider.health()), None

    try:
        (reachable, model_ready), ms = await _timed(ollama_check)
    except Exception as exc:
        add("ollama", "down", f"Error: {type(exc).__name__}", None)
    else:
        if not reachable:
            add("ollama", "down", "No responde", ms)
        elif model_ready is False:
            add(
                "ollama",
                "degraded",
                f"Conectado, pero el modelo {ctx.personal_ai.model} no está instalado",
                ms,
            )
        else:
            add("ollama", "ok", f"Modelo {ctx.personal_ai.model}", ms)

    if settings.agent_execution_enabled:

        async def executor_check() -> dict[str, Any]:
            return await asyncio.to_thread(executor_client.status, settings.agent_executor_socket)

        try:
            attestation, ms = await _timed(executor_check)
        except executor_client.ExecutorError:
            add("executor", "down", "No responde por su socket", None)
        else:
            verified = attestation.get("verified")
            failed = [k for k, v in attestation.get("checks", {}).items() if not v]
            add(
                "executor",
                "ok" if verified else "degraded",
                "Aislamiento verificado" if verified else f"Sin verificar: {', '.join(failed)}",
                ms,
            )
    else:
        add("executor", "disabled", "AGENT_EXECUTION_ENABLED=false", None)

    if settings.controller_socket:
        status, ms = await _timed(lambda: controller_status(ctx))
        if status is None:
            add("controller", "down", "No responde por su socket", None)
        else:
            add("controller", "ok", f"Supervisa {len(status.get('services', []))} contenedores", ms)
            for c in status.get("services", []):
                state, health = c.get("state"), c.get("health")
                container_status = (
                    "down"
                    if state != "running"
                    else "degraded"
                    if health == "unhealthy"
                    else "unknown"
                    if health == "starting"
                    else "ok"
                )
                add(
                    f"container:{c['name']}",
                    container_status,
                    f"{state}{f', salud {health}' if health else ''}",
                    None,
                    label=c["name"],
                    container=c,
                )
    else:
        add("controller", "disabled", "Perfil `control` no activo (CONTROLLER_SOCKET vacío)", None)
    return entries


def record_transitions(database: Database, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Guarda los cambios de estado respecto al último conocido. Devuelve los cambios."""
    changes = []
    now = int(time.time())
    with database.connect() as db:
        begin_write(db)
        for entry in entries:
            last = db.execute(
                "SELECT status FROM service_events WHERE service = ? "
                "ORDER BY ts DESC, id DESC LIMIT 1",
                (entry["name"],),
            ).fetchone()
            previous = last["status"] if last else None
            if previous == entry["status"]:
                continue
            db.execute(
                "INSERT INTO service_events (service, status, previous, detail, ts) "
                "VALUES (?, ?, ?, ?, ?)",
                (entry["name"], entry["status"], previous, entry["detail"], now),
            )
            changes.append(
                {"service": entry["name"], "status": entry["status"], "previous": previous}
            )
    return changes


def events(database: Database, service: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    query = "SELECT service, status, previous, detail, ts FROM service_events"
    params: list[Any] = []
    if service:
        query += " WHERE service = ?"
        params.append(service)
    query += " ORDER BY ts DESC, id DESC LIMIT ?"
    params.append(limit)
    with database.connect() as db:
        return [dict(r) for r in db.execute(query, params)]


def last_errors(database: Database) -> dict[str, dict[str, Any]]:
    """Último cambio a un estado no sano de cada servicio (para «último error»)."""
    with database.connect() as db:
        rows = db.execute(
            "SELECT service, status, detail, ts FROM service_events e "
            "WHERE status IN ('down', 'degraded') AND id = (SELECT MAX(id) FROM service_events "
            "WHERE service = e.service AND status IN ('down', 'degraded'))"
        ).fetchall()
    return {r["service"]: dict(r) for r in rows}
