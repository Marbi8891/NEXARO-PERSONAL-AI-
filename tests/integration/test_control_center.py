"""NEXARO Control Center (ADR-0052): `/api/control/*`.

Se prueba el comportamiento, no solo el 200:
- el bucle de supervisión guarda muestras y cambios de estado reales;
- las alertas se deduplican, escalan, se reconocen y se resuelven;
- los logs se redactan y se filtran;
- la exportación queda auditada;
- solo entra un administrador con sesión.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api.control import alerts, logbuffer, metrics
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.conftest import ORIGIN, PASSWORD, FakeProvider, audit_actions, login

HEADERS = {"Origin": ORIGIN}
READ_ENDPOINTS = [
    "/api/control/overview",
    "/api/control/services",
    "/api/control/services/backend/events",
    "/api/control/metrics?range=1h",
    "/api/control/thresholds",
    "/api/control/alerts",
    "/api/control/logs",
    "/api/control/logs/export",
    "/api/control/ai",
    "/api/control/agents",
    "/api/control/backups",
    "/api/control/security",
]


@pytest.fixture
def admin(logged_in: Callable[..., TestClient]) -> TestClient:
    return logged_in("cc-admin@example.com", role="admin")


def _tick(client: TestClient) -> dict[str, Any]:
    return asyncio.run(client.app.state.control_monitor.tick())  # type: ignore[attr-defined]


@pytest.mark.parametrize("path", READ_ENDPOINTS)
def test_every_endpoint_requires_an_admin_session(
    path: str, client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    assert client.get(path).status_code == 401
    assert logged_in(f"normal-{abs(hash(path))}@example.com").get(path).status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/api/control/thresholds/cpu_percent"),
        ("POST", "/api/control/alerts/cualquiera/acknowledge"),
        ("POST", "/api/control/backups/nexaro-20261207-000000-daily/verify"),
        ("POST", "/api/control/system/actions"),
        ("GET", "/api/control/system"),
        ("GET", "/api/control/system/stats"),
    ],
)
def test_control_routes_with_ids_or_actions_are_admin_only(
    method: str, path: str, client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    # Inventario de rutas con id (tests/security/test_conversation_isolation.py::test_12e): no
    # son recursos de un usuario, sino de la plataforma; cualquier no administrador recibe 403.
    body = {"warning": 1, "critical": 2} if method == "PUT" else {"action": "startup"}
    assert client.request(method, path, json=body, headers=HEADERS).status_code == 401
    user = logged_in(f"normal-id-{abs(hash(path))}@example.com")
    assert user.request(method, path, json=body, headers=HEADERS).status_code == 403


def test_mutations_require_admin_and_origin(
    admin: TestClient, logged_in: Callable[..., TestClient], database: Database
) -> None:
    user = logged_in("normal-mut@example.com")
    body = {"warning": 50, "critical": 60}
    assert (
        user.put("/api/control/thresholds/cpu_percent", json=body, headers=HEADERS).status_code
        == 403
    )
    assert (
        admin.put("/api/control/thresholds/cpu_percent", json=body).status_code == 403
    )  # sin Origin
    assert alerts.thresholds(database)["cpu_percent"]["warning"] == 80


def test_overview_reports_real_components(
    admin: TestClient, provider: FakeProvider, settings: Settings
) -> None:
    assert {s["name"]: s for s in admin.get("/api/control/overview").json()["services"]}[
        "frontend"
    ]["status"] == "down"  # en los tests no hay frontend: el estado lo dice, no lo inventa
    settings.frontend_path.mkdir(parents=True, exist_ok=True)
    (settings.frontend_path / "index.html").write_text("<!doctype html>")
    body = admin.get("/api/control/overview").json()
    by_name = {s["name"]: s for s in body["services"]}
    assert by_name["backend"]["status"] == "ok"
    assert by_name["database"]["status"] == "ok" and by_name["database"]["response_ms"] is not None
    assert by_name["ollama"]["status"] == "ok"
    assert by_name["executor"]["status"] == "disabled"
    assert by_name["controller"]["status"] == "disabled"
    assert by_name["frontend"]["depends_on"] == ["backend"]
    assert (
        body["resources"]["temperature_c"] is None
    )  # no hay sensores en el contenedor: no se inventa
    assert body["status"] in ("ok", "degraded", "warning")
    text = json.dumps(body).lower()
    for leaked in (PASSWORD.lower(), "password_hash", "token_hash"):
        assert leaked not in text

    provider.healthy = False
    body = admin.get("/api/control/overview").json()
    assert {s["name"]: s for s in body["services"]}["ollama"]["status"] == "down"
    assert body["status"] == "critical"


def test_monitor_tick_stores_samples_transitions_and_alerts(
    admin: TestClient, provider: FakeProvider, database: Database
) -> None:
    first = _tick(admin)
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM metric_samples").fetchone()[0] == 1
        events = {r["service"]: r["status"] for r in db.execute("SELECT * FROM service_events")}
    assert events["ollama"] == "ok" and events["executor"] == "disabled"
    assert {c["service"] for c in first["changes"]} >= {"backend", "ollama"}

    # Sin cambios, una segunda vuelta no repite eventos.
    assert _tick(admin)["changes"] == []

    provider.healthy = False
    changes = _tick(admin)["changes"]
    assert {"service": "ollama", "status": "down", "previous": "ok"} in changes
    active = admin.get("/api/control/alerts").json()["alerts"]
    ollama = [a for a in active if a["rule"] == "service_unavailable" and a["target"] == "ollama"]
    assert len(ollama) == 1 and ollama[0]["severity"] == "critical"

    _tick(admin)  # el incidente sigue: la misma alerta, no otra
    active = admin.get("/api/control/alerts").json()["alerts"]
    ollama = [a for a in active if a["rule"] == "service_unavailable" and a["target"] == "ollama"]
    assert len(ollama) == 1 and ollama[0]["occurrences"] == 2

    provider.healthy = True
    _tick(admin)
    resolved = admin.get("/api/control/alerts?status=resolved").json()["alerts"]
    assert any(a["target"] == "ollama" and a["resolved_at"] for a in resolved)
    events = admin.get("/api/control/services/ollama/events").json()["events"]
    assert [e["status"] for e in events][:3] == ["ok", "down", "ok"]


def test_alert_lifecycle_dedup_escalation_ack_and_hysteresis(
    database: Database, admin: TestClient
) -> None:
    limits = alerts.thresholds(database)
    alerts.apply(database, [alerts.numeric("cpu_percent", 85, limits)], now=1000)
    alerts.apply(database, [alerts.numeric("cpu_percent", 86, limits)], now=1060)
    [alert] = alerts.list_alerts(database, "active")
    assert (
        alert["severity"] == "warning" and alert["occurrences"] == 2 and alert["first_seen"] == 1000
    )

    response = admin.post(f"/api/control/alerts/{alert['id']}/acknowledge", headers=HEADERS)
    assert response.status_code == 200
    assert (
        admin.post(f"/api/control/alerts/{alert['id']}/acknowledge", headers=HEADERS).status_code
        == 409
    )
    assert "control.alert.acknowledge" in audit_actions(database)

    # Empeora a crítica: vuelve a quedar abierta (el reconocimiento era de la advertencia).
    alerts.apply(database, [alerts.numeric("cpu_percent", 97, limits)], now=1120)
    [alert] = alerts.list_alerts(database, "active")
    assert alert["severity"] == "critical" and alert["status"] == "open"

    # 75 % sigue por encima de la histéresis (80 * 0,9 = 72): no se cierra todavía.
    alerts.apply(database, [alerts.numeric("cpu_percent", 75, limits)], now=1180)
    assert alerts.list_alerts(database, "active")
    alerts.apply(database, [alerts.numeric("cpu_percent", 60, limits)], now=1240)
    assert alerts.list_alerts(database, "active") == []
    # Un nuevo incidente es una alerta nueva.
    alerts.apply(database, [alerts.numeric("cpu_percent", 90, limits)], now=1300)
    assert len(alerts.list_alerts(database, "all")) == 2


def test_thresholds_are_validated_audited_and_used(admin: TestClient, database: Database) -> None:
    bad = admin.put(
        "/api/control/thresholds/cpu_percent", json={"warning": 90, "critical": 50}, headers=HEADERS
    )
    assert bad.status_code == 422
    assert (
        admin.put(
            "/api/control/thresholds/nope", json={"warning": 1, "critical": 2}, headers=HEADERS
        ).status_code
        == 404
    )
    ok = admin.put(
        "/api/control/thresholds/cpu_percent", json={"warning": 10, "critical": 20}, headers=HEADERS
    )
    assert ok.status_code == 200 and ok.json()["warning"] == 10
    assert "control.threshold.update" in audit_actions(database)
    finding = alerts.numeric("cpu_percent", 15, alerts.thresholds(database))
    assert finding.severity == "warning"


def test_metrics_history_rates_reset_and_downsampling(
    admin: TestClient, database: Database
) -> None:
    base = dict.fromkeys(metrics.COLUMNS)
    rows = [
        {**base, "ts": 1000, "requests_total": 100, "errors_5xx": 0, "generations_active": 0},
        {**base, "ts": 1060, "requests_total": 160, "errors_5xx": 3, "generations_active": 0},
        # reinicio del proceso: el contador vuelve a empezar
        {**base, "ts": 1120, "requests_total": 30, "errors_5xx": 0, "generations_active": 1},
    ]
    for row in rows:
        metrics.store(database, row, retention_days=7)
    points = metrics.history(database, "1h", now=1200)["points"]
    assert points[0]["requests_per_min"] is None
    assert points[1]["requests_per_min"] == 60 and points[1]["error_rate_5xx"] == 5.0
    assert points[2]["requests_per_min"] == 30 and points[2]["error_rate_5xx"] == 0.0

    for i in range(1000):
        metrics.store(
            database,
            {**base, "ts": 2000 + i, "requests_total": i, "errors_5xx": 0, "generations_active": 0},
            retention_days=7,
        )
    assert len(metrics.history(database, "1h", now=3000)["points"]) == metrics.MAX_POINTS
    # Retención: lo anterior al plazo se borra al guardar.
    metrics.store(
        database,
        {
            **base,
            "ts": 1000 + 8 * 86400,
            "requests_total": 0,
            "errors_5xx": 0,
            "generations_active": 0,
        },
        retention_days=7,
    )
    with database.connect() as db:
        assert db.execute("SELECT MIN(ts) FROM metric_samples").fetchone()[0] == 1000 + 8 * 86400
    assert admin.get("/api/control/metrics?range=2y").status_code == 422


def test_cpu_percent_is_computed_from_cgroup_usage_between_samples(admin: TestClient) -> None:
    readings = iter([1_000_000, 1_500_000])
    sampler = metrics.Sampler(admin.app.state.ctx, cpu_reader=lambda: next(readings))  # type: ignore[attr-defined]
    assert sampler._cpu_percent(100.0, 1) is None
    assert sampler._cpu_percent(101.0, 1) == 50.0


def test_logs_are_redacted_filtered_and_exported_with_audit(
    admin: TestClient, database: Database
) -> None:
    log = logging.getLogger("nexaro.test.control")
    log.warning(
        "marcador-cc-7f3 fallida password=hunter2 token: abc123 "
        "Bearer eyJhbGciOiJIUzI1NiJ9.x nxr_SECRETO1234"
    )
    log.info("mensaje informativo corriente")
    # El búfer es único por proceso: un marcador propio evita mezclar registros de otros tests.
    body = admin.get("/api/control/logs?level=WARNING&q=marcador-cc-7f3").json()
    [entry] = body["entries"]
    for secret in ("hunter2", "abc123", "eyJhbGciOiJIUzI1NiJ9", "SECRETO1234"):
        assert secret not in entry["message"]
    assert entry["message"].count("[REDACTED]") == 4
    assert "backend" in body["sources"]
    infos = admin.get("/api/control/logs?q=informativo").json()["entries"]
    assert infos and all("informativo" in e["message"] for e in infos)
    assert admin.get("/api/control/logs?q=informativo&level=ERROR").json()["entries"] == []

    exported = admin.get("/api/control/logs/export?level=WARNING")
    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]
    assert "hunter2" not in exported.text
    assert "control.logs.export" in audit_actions(database)


def test_logs_filter_by_request_id_and_reject_bad_input(admin: TestClient) -> None:
    response = admin.get("/api/control/overview")
    request_id = response.headers.get("x-request-id")
    assert request_id
    logging.getLogger("nexaro.test.control").info("dentro de una petición")  # sin request_id
    entries = admin.get(f"/api/control/logs?request_id={request_id}").json()["entries"]
    assert all(e["request_id"] == request_id for e in entries)
    assert admin.get("/api/control/logs?source=../../etc").status_code == 422
    assert (
        admin.get("/api/control/logs?source=container:ollama").status_code == 404
    )  # sin controller
    assert admin.get("/api/control/logs?since=ayer").status_code == 422


def test_log_text_search_covers_structured_fields(admin: TestClient) -> None:
    # Los registros de acceso dicen «request»; la ruta y el estado van en campos estructurados.
    admin.get("/api/control/thresholds")
    found = admin.get("/api/control/logs?q=/api/control/thresholds&limit=50").json()["entries"]
    assert found and all(e["fields"]["path"].startswith("/api/control/thresholds") for e in found)


def test_rate_limit_applies_per_admin(
    settings: Settings, provider: FakeProvider, add_user: Callable[..., str]
) -> None:
    add_user("rl-admin@example.com", role="admin")
    limited = settings.model_copy(update={"control_requests_per_minute": 10})
    with TestClient(create_app(limited, chat_provider=provider)) as client:
        login(client, "rl-admin@example.com")
        codes = [client.get("/api/control/thresholds").status_code for _ in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_ai_agents_backups_security_modules(admin: TestClient) -> None:
    ai = admin.get("/api/control/ai").json()
    assert ai["active_model"] and "router" in ai and isinstance(ai["recent_decisions"], list)
    agents = admin.get("/api/control/agents").json()
    assert agents["can_cancel_runs"] is False and agents["execution"]["enabled"] is False
    assert {a["id"] for a in agents["agents"]} >= {"general"}
    backups = admin.get("/api/control/backups").json()
    assert backups["last"]["status"] == "not_configured" and backups["history"] is None
    security = admin.get("/api/control/security").json()
    assert [a["email"] for a in security["admins"]] == ["cc-admin@example.com"]
    assert security["sessions"]["active"] >= 1
    assert any(c["name"].startswith("Controller") for c in security["controls"])


def test_scrub_patterns() -> None:
    assert logbuffer.scrub('{"api_key": "abc"}') == '{"api_key": "[REDACTED]"}'
    assert "abcdefghij" not in logbuffer.scrub("Authorization: Bearer abcdefghij")
    assert "abcdefghij" not in logbuffer.scrub("Bearer abcdefghij")
    assert logbuffer.scrub("todo normal") == "todo normal"


@pytest.mark.parametrize(
    ("text", "stream", "level"),
    [
        ('time=2026-12-07 level=ERROR source=server.go msg="load failed"', "stderr", "ERROR"),
        ("time=2026-12-07 level=WARN msg=slow", "stderr", "WARNING"),
        ("ERROR Authorization: Bearer abcdefghijklmnop123456", "stderr", "ERROR"),
        ("Traceback (most recent call last):", "stderr", "ERROR"),
        ("algo por stderr sin nivel", "stderr", "WARNING"),
        ("arranque normal", "stdout", "INFO"),
        ('{"level": "error", "logger": "nexaro", "message": "x"}', "stdout", "ERROR"),
    ],
)
def test_container_log_levels_are_detected(text: str, stream: str, level: str) -> None:
    # Visto con Docker real: «ERROR ...» por stderr salía como WARNING.
    from nexaro_api.routers.control import _parse_container_line

    entry = _parse_container_line({"ts": "t", "stream": stream, "text": text})
    assert entry["level"] == level
    assert "abcdefghijklmnop123456" not in entry["message"]
