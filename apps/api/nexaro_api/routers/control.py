"""NEXARO Control Center (ADR-0052): `/api/control/*`, solo para administradores con sesión de
navegador (AdminUser no acepta claves de API). Las mutaciones exigen además `Origin` válido y
quedan en la auditoría. Ocultar botones en la interfaz no es la medida de seguridad: lo es esta
capa.

La lógica vive en `nexaro_api/control/` (métricas, alertas, servicios y logs); aquí solo hay
validación, autorización, límites y auditoría.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from ai_gateway.usage import UsageStore
from nexaro_api import system_status
from nexaro_api.control import alerts, logbuffer, metrics, network, services
from nexaro_api.deps import AdminUser, Ctx, client_ip, validate_origin
from nexaro_core.audit import list_events, record_event, security_summary
from nexaro_core.identity import get_registration_enabled
from products.agent_runtime import executor_client
from products.personal_ai.agents import public_agents


def _rate_limited(request: Request, admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    key = f"control:{admin['id']}"
    if ctx.control_limiter.is_limited(key):
        raise HTTPException(
            status_code=429,
            detail="Demasiadas peticiones al Control Center. Espera un momento.",
            headers={"Retry-After": "30"},
        )
    ctx.control_limiter.record(key)
    return admin


Admin = Annotated[dict[str, Any], Depends(_rate_limited)]
router = APIRouter(prefix="/api/control", tags=["control-center"])

ADMIN_ACTIONS = ("admin.", "control.", "agent_approval.", "agent_execution.", "auth.lockout")


def _audit(
    ctx: Ctx,
    request: Request,
    admin: dict[str, Any],
    action: str,
    outcome: str,
    details: dict[str, Any],
    target: str | None = None,
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            outcome,  # type: ignore[arg-type]
            actor_user_id=admin["id"],
            target_type="control",
            target_id=target,
            ip=client_ip(request),
            details=details,
        )


def _recent_admin_operations(ctx: Ctx, limit: int = 10) -> list[dict[str, Any]]:
    with ctx.database.connect() as db:
        events = list_events(db, limit=200)
    picked = [e for e in events if e["action"].startswith(ADMIN_ACTIONS)][:limit]
    return [
        {k: e.get(k) for k in ("occurred_at", "action", "outcome", "actor_user_id", "target_id")}
        for e in picked
    ]


# --- Overview -------------------------------------------------------------------------------


@router.get("/overview")
async def overview(request: Request, admin: Admin, ctx: Ctx) -> dict[str, Any]:
    """Estado global en una llamada: servicios, recursos, IA, alertas y últimas operaciones."""
    entries = await services.collect(ctx)
    monitor = request.app.state.control_monitor
    latest = await asyncio.to_thread(metrics.history, ctx.database, "1h")
    sample = latest["points"][-1] if latest["points"] else None
    worst = "ok"
    for e in entries:
        if e["status"] == "down" and e["name"] not in ("controller",):
            worst = "critical"
        elif e["status"] in ("degraded", "down") and worst == "ok":
            worst = "degraded"
    active = await asyncio.to_thread(alerts.list_alerts, ctx.database, "active", 50)
    if any(a["severity"] == "critical" for a in active):
        worst = "critical"
    elif active and worst == "ok":
        worst = "warning"
    snapshot = ctx.metrics.snapshot()
    buffer = logbuffer.current()
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="milliseconds")
    return {
        "status": worst,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "services": entries,
        "resources": {
            "cpu_percent": sample["cpu_percent"] if sample else None,
            "load_1m": system_status._cpu()["load_1m"],
            "memory": system_status._memory(),
            "disk": system_status._disk(ctx.settings.database_path.parent),
            "temperature_c": None,  # Docker Desktop (WSL2) no expone sensores: no se inventa
            "sample_ts": sample["ts"] if sample else None,
        },
        "api": {
            "latency_ms": snapshot["latency_ms"],
            "requests_total": snapshot["requests_total"],
            "requests_by_class": snapshot["requests_by_class"],
            "uptime_seconds": snapshot["uptime_seconds"],
            "recent_errors": snapshot["recent_errors"][:5],
            "log_counts_1h": buffer.counts_since(since) if buffer else None,
        },
        "ai": {
            "model": ctx.personal_ai.model,
            "generations": system_status._generations(ctx),
            "agents": len(public_agents()),
        },
        "alerts": {"active": active[:10], "count": len(active)},
        "operations": _recent_admin_operations(ctx),
        "monitor": {
            "interval_seconds": ctx.settings.control_sample_seconds,
            "last_tick": monitor.last_tick,
        },
    }


# --- Infraestructura ------------------------------------------------------------------------


@router.get("/services")
async def list_services(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    entries = await services.collect(ctx)
    errors = await asyncio.to_thread(services.last_errors, ctx.database)
    for entry in entries:
        entry["last_error"] = errors.get(entry["name"])
    return {"services": entries}


@router.get("/services/{name}/events")
def service_events(
    name: str, admin: Admin, ctx: Ctx, limit: int = Query(50, ge=1, le=500)
) -> dict[str, Any]:
    if len(name) > 100:
        raise HTTPException(status_code=422, detail="Nombre de servicio no válido")
    return {"service": name, "events": services.events(ctx.database, name, limit)}


# --- Rendimiento ----------------------------------------------------------------------------


@router.get("/metrics")
def metrics_history(
    admin: Admin, ctx: Ctx, range: Literal["1h", "6h", "24h", "7d"] = "1h"
) -> dict[str, Any]:
    return {
        **metrics.history(ctx.database, range),
        "thresholds": alerts.thresholds(ctx.database),
        "interval_seconds": ctx.settings.control_sample_seconds,
    }


class ThresholdUpdate(BaseModel):
    warning: float = Field(ge=0, le=1_000_000)
    critical: float = Field(ge=0, le=1_000_000)


@router.get("/thresholds")
def get_thresholds(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    return {"thresholds": list(alerts.thresholds(ctx.database).values())}


@router.put("/thresholds/{key}")
def put_threshold(
    key: str, body: ThresholdUpdate, request: Request, admin: Admin, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        alerts.set_threshold(ctx.database, key, body.warning, body.critical, admin["id"])
    except KeyError:
        raise HTTPException(status_code=404, detail="Umbral desconocido") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    _audit(
        ctx,
        request,
        admin,
        "control.threshold.update",
        "success",
        {"key": key, "warning": body.warning, "critical": body.critical},
        key,
    )
    return alerts.thresholds(ctx.database)[key]


# --- Alertas --------------------------------------------------------------------------------


@router.get("/alerts")
def get_alerts(
    admin: Admin,
    ctx: Ctx,
    status: Literal["active", "open", "acknowledged", "resolved", "all"] = "active",
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    return {"alerts": alerts.list_alerts(ctx.database, None if status == "all" else status, limit)}


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: str, request: Request, admin: Admin, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    if len(alert_id) > 64:
        raise HTTPException(status_code=422, detail="Identificador no válido")
    if not alerts.acknowledge(ctx.database, alert_id, admin["id"]):
        raise HTTPException(status_code=409, detail="La alerta no existe o no está abierta")
    _audit(ctx, request, admin, "control.alert.acknowledge", "success", {}, alert_id)
    return {"acknowledged": alert_id}


# --- Logs y diagnóstico ---------------------------------------------------------------------

LOG_LIMIT_MAX = 1000


def _query_logs(
    ctx: Ctx,
    source: str,
    level: str | None,
    q: str | None,
    request_id: str | None,
    since: str | None,
    until: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    if source == "backend":
        buffer = logbuffer.current()
        if buffer is None:
            return []
        return buffer.query(
            level=level, text=q, request_id=request_id, since=since, until=until, limit=limit
        )
    if not source.startswith("container:") or not ctx.settings.controller_socket:
        raise HTTPException(status_code=404, detail="Fuente de logs no disponible")
    try:
        response = services.controller_call(
            ctx,
            {
                "op": "logs",
                "service": source.removeprefix("container:"),
                "tail": limit,
                "since": since,
            },
            timeout=15,
        )
    except executor_client.ExecutorRejected as exc:
        raise HTTPException(status_code=404, detail=f"Controller: {exc.code}") from None
    except executor_client.ExecutorError:
        raise HTTPException(status_code=503, detail="El controller no responde") from None
    lines = []
    minimum = logbuffer.level_number(level) if level else 0
    for line in response.get("lines", []):
        entry = _parse_container_line(line)
        if minimum and logbuffer.level_number(entry["level"]) < minimum:
            continue
        if q and q.lower() not in entry["message"].lower():
            continue
        if request_id and entry.get("request_id") != request_id:
            continue
        if until and entry["ts"] and entry["ts"] > until:
            continue
        lines.append(entry)
    return list(reversed(lines))[:limit]


# Texto plano: `level=error` (Ollama y otros en Go) o la palabra al principio de la línea. Si no se
# reconoce nada, stderr cuenta como WARNING y stdout como INFO.
_LEVEL_FIELD = re.compile(r"\blevel=\"?(debug|info|warn|warning|error|fatal|critical)\b", re.I)
_LEVEL_WORD = re.compile(r"^\W*(DEBUG|INFO|WARN|WARNING|ERROR|FATAL|CRITICAL|Traceback)\b")
_LEVEL_NAMES = {"WARN": "WARNING", "FATAL": "CRITICAL", "TRACEBACK": "ERROR"}


def _text_level(text: str, stderr: bool) -> str:
    found = _LEVEL_FIELD.search(text) or _LEVEL_WORD.search(text)
    if found:
        word = found.group(1).upper()
        return _LEVEL_NAMES.get(word, word)
    return "WARNING" if stderr else "INFO"


def _parse_container_line(line: dict[str, Any]) -> dict[str, Any]:
    """Una línea de `docker logs` (el controller ya la redacta; se vuelve a redactar aquí). Si es
    JSON de NEXARO se aprovechan nivel, logger y request_id."""
    text = str(line.get("text", ""))
    entry = {
        "ts": line.get("ts"),
        "level": "INFO",
        "logger": line.get("stream", "stdout"),
        "message": text,
        "request_id": None,
    }
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            entry.update(
                level=str(data.get("level", "INFO")).upper(),
                logger=str(data.get("logger", entry["logger"])),
                message=str(data.get("message", text)),
                request_id=data.get("request_id"),
            )
    else:
        entry["level"] = _text_level(text, line.get("stream") == "stderr")
    entry["message"] = logbuffer.scrub(entry["message"])[:4000]
    return entry


LogQuery = dict[str, Any]


def log_query(
    source: str = Query(
        "backend", max_length=120, pattern=r"^(backend|container:[a-zA-Z0-9_.-]+)$"
    ),
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] | None = None,
    q: str | None = Query(None, max_length=200),
    request_id: str | None = Query(None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
    since: str | None = Query(None, max_length=40),
    until: str | None = Query(None, max_length=40),
    limit: int = Query(200, ge=1, le=LOG_LIMIT_MAX),
) -> LogQuery:
    for value in (since, until):
        if value is not None:
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=422, detail="Fecha no válida (ISO 8601)") from None
    return {
        "source": source,
        "level": level,
        "q": q,
        "request_id": request_id,
        "since": since,
        "until": until,
        "limit": limit,
    }


@router.get("/logs")
async def get_logs(
    admin: Admin, ctx: Ctx, query: Annotated[LogQuery, Depends(log_query)]
) -> dict[str, Any]:
    entries = await asyncio.to_thread(_query_logs, ctx, **query)
    sources = ["backend"]
    status = await services.controller_status(ctx)
    if status:
        sources += [f"container:{c['name']}" for c in status.get("services", [])]
    return {"entries": entries, "sources": sources, "query": query}


@router.get("/logs/export")
async def export_logs(
    request: Request, admin: Admin, ctx: Ctx, query: Annotated[LogQuery, Depends(log_query)]
) -> Response:
    """Descarga JSON de los registros filtrados (ya redactados). Queda en la auditoría."""
    entries = await asyncio.to_thread(_query_logs, ctx, **query)
    _audit(
        ctx,
        request,
        admin,
        "control.logs.export",
        "success",
        {"source": query["source"], "level": query["level"], "count": len(entries)},
    )
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return Response(
        json.dumps(
            {"exported_at": stamp, "query": query, "entries": entries}, ensure_ascii=False, indent=1
        ),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="nexaro-logs-{stamp}.json"',
            "Cache-Control": "no-store",
        },
    )


# --- IA y modelos ---------------------------------------------------------------------------


@router.get("/ai")
async def ai_status(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    router_info = await ctx.personal_ai.router_status()
    try:
        inference = await asyncio.to_thread(UsageStore(ctx.database).inference, 1)
    except sqlite3.Error:
        inference = []
    describe = getattr(ctx.provider, "describe", None)
    routes = await describe() if describe is not None else []
    with ctx.database.connect() as db:
        failures = [
            dict(r)
            for r in db.execute(
                "SELECT model, status, COUNT(*) AS n, MAX(created_at) AS last_at FROM model_usage "
                "WHERE status <> 'ok' "
                "AND created_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day') "
                "GROUP BY model, status ORDER BY n DESC LIMIT 20"
            )
        ]
    return {
        "active_model": ctx.personal_ai.model,
        "router": router_info,
        "recent_decisions": ctx.personal_ai.recent_routing()[:20],
        "routes": [
            {k: r.get(k) for k in ("provider", "model", "healthy", "model_installed", "circuit")}
            for r in routes
        ],
        "loaded": await system_status._loaded_models(ctx.provider),
        "inference_24h": inference,
        "failures_24h": failures,
    }


# --- Agentes --------------------------------------------------------------------------------


@router.get("/agents")
async def agents_status(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        approvals = {
            r["status"]: r["n"]
            for r in db.execute("SELECT status, COUNT(*) AS n FROM agent_approvals GROUP BY status")
        }
        runs = [
            dict(r)
            for r in db.execute(
                "SELECT occurred_at, outcome, actor_user_id, target_id, details FROM audit_events "
                "WHERE action = 'agent_execution.run' ORDER BY id DESC LIMIT 50"
            )
        ]
    for run in runs:
        try:
            run["details"] = json.loads(run["details"]) if run["details"] else {}
        except ValueError:
            run["details"] = {}
    execution: dict[str, Any] = {"enabled": ctx.settings.agent_execution_enabled}
    if execution["enabled"]:
        try:
            execution["executor"] = await asyncio.to_thread(
                executor_client.status, ctx.settings.agent_executor_socket
            )
        except executor_client.ExecutorError:
            execution["executor"] = None
    return {
        "agents": public_agents(),
        "execution": execution,
        "approvals": approvals,
        "runs": runs,
        "generations": system_status._generations(ctx),
        # El ejecutor procesa una ejecución cada vez y no ofrece cancelación segura: no se simula.
        "can_cancel_runs": False,
    }


# --- Backups --------------------------------------------------------------------------------


@router.get("/backups")
async def backups(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    result: dict[str, Any] = {"last": system_status._backups(ctx), "history": None}
    if ctx.settings.controller_socket:
        try:
            response = await asyncio.to_thread(services.controller_call, ctx, {"op": "backups"}, 10)
            result["history"] = response.get("backups")
            result["history_root"] = response.get("root")
        except executor_client.ExecutorError:
            result["history"] = None
    return result


# --- Seguridad ------------------------------------------------------------------------------


@router.get("/security")
def security(admin: Admin, ctx: Ctx, days: int = Query(14, ge=1, le=90)) -> dict[str, Any]:
    settings = ctx.settings
    with ctx.database.connect() as db:
        summary = security_summary(db, days=days)
        admins = [
            dict(r)
            for r in db.execute(
                "SELECT id, email, is_active, created_at FROM users "
                "WHERE role = 'admin' ORDER BY email"
            )
        ]
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")  # mismo formato que identity
        sessions = db.execute(
            "SELECT COUNT(*) AS n, COUNT(DISTINCT user_id) AS users FROM sessions "
            "WHERE revoked_at IS NULL AND expires_at > ?",
            (now,),
        ).fetchone()
        registration = get_registration_enabled(db)
    controls = [
        {
            "name": "Cookies de sesión seguras",
            "ok": bool(settings.cookie_secure),
            "detail": "Secure"
            if settings.cookie_secure
            else "Sin Secure (solo aceptable en local sin HTTPS)",
        },
        {
            "name": "Orígenes permitidos",
            "ok": bool(settings.allowed_origins),
            "detail": ", ".join(sorted(settings.allowed_origins)),
        },
        {
            "name": "Registro de usuarios",
            "ok": True,
            "detail": "Abierto con aprobación" if registration else "Cerrado",
        },
        {
            "name": "Documentación de la API",
            "ok": settings.environment != "production" or not settings.api_docs,
            "detail": "Oculta en producción",
        },
        {
            "name": "Ejecución de agentes",
            "ok": True,
            "detail": "Activada (aislada, con aprobación)"
            if settings.agent_execution_enabled
            else "Desactivada",
        },
        {
            "name": "Controller (acceso a Docker)",
            "ok": True,
            "detail": "Activo: único componente con el socket de Docker"
            if settings.controller_socket
            else "No configurado",
        },
    ]
    return {
        "days": days,
        "summary": summary,
        "admins": admins,
        "sessions": {"active": sessions["n"], "users": sessions["users"]},
        "controls": controls,
    }


# --- Sistema (ciclo de vida vía controller) -------------------------------------------------

DESTRUCTIVE = {"stop", "restart", "shutdown"}
CONFIRM_WORD = "CONFIRMAR"


class SystemAction(BaseModel):
    action: Literal["start", "stop", "restart", "recover", "shutdown", "startup"]
    service: str | None = Field(
        default=None, max_length=100, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*$"
    )
    # Las acciones destructivas exigen escribir la palabra de confirmación: un clic no basta.
    confirm: str | None = Field(default=None, max_length=20)


def _controller_or_503(ctx: Ctx) -> None:
    if not ctx.settings.controller_socket:
        raise HTTPException(status_code=503, detail="Controller no configurado (perfil `control`)")


@router.get("/system")
async def system(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    if not ctx.settings.controller_socket:
        return {"configured": False, "status": None, "journal": []}
    try:
        status = await asyncio.to_thread(services.controller_call, ctx, {"op": "status"}, 10)
        journal = await asyncio.to_thread(
            services.controller_call, ctx, {"op": "journal", "limit": 30}, 10
        )
    except executor_client.ExecutorError:
        return {
            "configured": True,
            "status": None,
            "journal": [],
            "error": "El controller no responde",
        }
    return {
        "configured": True,
        "status": status,
        "journal": journal.get("journal", []),
        "destructive": sorted(DESTRUCTIVE),
        "confirm_word": CONFIRM_WORD,
    }


@router.get("/system/stats")
async def system_stats(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    _controller_or_503(ctx)
    try:
        response = await asyncio.to_thread(services.controller_call, ctx, {"op": "stats"}, 30)
    except executor_client.ExecutorError:
        raise HTTPException(status_code=503, detail="El controller no responde") from None
    return {"stats": response.get("stats", [])}


@router.post("/system/actions")
async def system_action(
    body: SystemAction, request: Request, admin: Admin, ctx: Ctx
) -> dict[str, Any]:
    """Arranca, para, reinicia o recupera servicios de la lista cerrada del controller.

    - **Origen y confirmación.** Exige `Origin` válido y, en las acciones destructivas, la
      palabra de confirmación.
    - **Auditoría.** Se audita la petición ANTES de llamar al controller, porque parar o
      reiniciar el backend corta esta misma petición; el resultado lo registra el diario del
      controller. Si la respuesta llega, se audita también el resultado.
    """
    validate_origin(request, ctx)
    _controller_or_503(ctx)
    if body.action in DESTRUCTIVE and body.confirm != CONFIRM_WORD:
        raise HTTPException(status_code=422, detail=f"Escribe {CONFIRM_WORD} para confirmar")
    details = {"action": body.action, "service": body.service}
    _audit(ctx, request, admin, "control.system.request", "success", details, body.service)
    try:
        response = await asyncio.to_thread(
            services.controller_call,
            ctx,
            {
                "op": "action",
                "action": body.action,
                "service": body.service,
                "actor": admin["email"],
            },
            # shutdown/startup recorren varios servicios, cada uno con su timeout.
            float(ctx.settings.controller_action_timeout) * 4 + 30,
        )
    except executor_client.ExecutorRejected as exc:
        _audit(
            ctx,
            request,
            admin,
            "control.system.action",
            "failure",
            {**details, "error": exc.code},
            body.service,
        )
        status = 409 if exc.code == "busy" else 422
        detail = (
            "Ya hay otra operación en curso" if exc.code == "busy" else f"Controller: {exc.code}"
        )
        raise HTTPException(status_code=status, detail=detail) from None
    except executor_client.ExecutorError:
        _audit(
            ctx,
            request,
            admin,
            "control.system.action",
            "failure",
            {**details, "error": "unavailable"},
            body.service,
        )
        raise HTTPException(status_code=503, detail="El controller no responde") from None
    outcome: dict[str, Any] = response["outcome"]
    _audit(
        ctx,
        request,
        admin,
        "control.system.action",
        "success" if outcome.get("ok") else "failure",
        {**details, "ok": outcome.get("ok"), "partial": outcome.get("partial")},
        body.service,
    )
    return {k: outcome.get(k) for k in ("action", "service", "ok", "partial", "results")}


@router.post("/backups/{name}/verify")
async def verify_backup(name: str, request: Request, admin: Admin, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    _controller_or_503(ctx)
    if len(name) > 100:
        raise HTTPException(status_code=422, detail="Nombre no válido")
    try:
        response = await asyncio.to_thread(
            services.controller_call, ctx, {"op": "verify_backup", "name": name}, 120
        )
    except executor_client.ExecutorRejected as exc:
        raise HTTPException(
            status_code=404 if exc.code == "backup_not_found" else 422, detail=exc.code
        ) from None
    except executor_client.ExecutorError:
        raise HTTPException(status_code=503, detail="El controller no responde") from None
    verification: dict[str, Any] = response["verification"]
    _audit(
        ctx,
        request,
        admin,
        "control.backup.verify",
        "success" if verification["ok"] else "failure",
        {"name": name, "ok": verification["ok"]},
        name,
    )
    return verification


# --- NEXARO Private Network (ADR-0053) ------------------------------------------------------
# Solo lectura: el backend no puede cambiar Tailscale (vive en Windows). Las operaciones que
# cambian la red las hace el propietario con scripts/remote_access.ps1; `plan` le da los comandos.


@router.get("/network")
async def network_status(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    report = await asyncio.to_thread(network.report, ctx.settings)
    active = await asyncio.to_thread(alerts.list_alerts, ctx.database, "active", 200)
    report["alerts"] = [a for a in active if str(a["rule"]).startswith("network_")]
    return report


@router.get("/network/plan")
async def network_plan(admin: Admin, ctx: Ctx) -> dict[str, Any]:
    snapshot = await asyncio.to_thread(
        network.load, ctx.settings.network_status_path, ctx.settings.network_stale_seconds
    )
    return {"state": snapshot["state"], "steps": network.plan(snapshot, ctx.settings)}
