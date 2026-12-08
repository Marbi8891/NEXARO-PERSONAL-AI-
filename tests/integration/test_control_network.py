"""NEXARO Private Network (ADR-0053): el backend lee la instantánea del agente de Windows.

Sin Tailscale real: cada prueba escribe la instantánea que escribiría el agente
(tests/unit/test_remote_access_agent.py prueba que el agente la escribe así).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api.control import alerts, network
from nexaro_api.control.monitor import findings
from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.conftest import ORIGIN

DNS = "thinkpad.tail1234.ts.net"
URL = f"https://{DNS}"


def device(name: str, *, is_self: bool = False, online: bool = True) -> dict[str, Any]:
    return {
        "name": name,
        "dns_name": f"{name}.tail1234.ts.net",
        "ips": ["100.64.0.9"],
        "os": "windows" if is_self else "android",
        "online": online,
        "last_seen": None if online else "2026-12-07T20:15:00Z",
        "is_self": is_self,
        "exit_node": False,
        "tags": [],
    }


def snapshot(**changes: Any) -> dict[str, Any]:
    """Instantánea sana: Tailscale conectado y Serve publicando NEXARO en 8002."""
    data: dict[str, Any] = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "agent": {"host": "THINKPAD", "interval_minutes": 1},
        "nexaro": {
            "port": 8002,
            "port_source": "docker",
            "backend": "nexaro-backend",
            "backend_ports": ["8000/tcp -> 127.0.0.1:8002"],
            "backend_loopback_only": True,
            "controller_ports": ["8003/tcp -> 127.0.0.1:8005"],
            "health": {
                "url": "http://127.0.0.1:8002/api/health/live",
                "ok": True,
                "status": 200,
                "ms": 12,
                "error": None,
            },
        },
        "ollama": [{"name": "ollama", "published": False, "ports": ""}],
        "docker": {"available": True},
        "tailscale": {
            "installed": True,
            "version": "1.90.0-t",
            "backend_state": "Running",
            "magic_dns_suffix": "tail1234.ts.net",
            "cert_domains": [DNS],
            "health": [],
            "self": {**device("thinkpad", is_self=True), "dns_name": DNS, "ips": ["100.64.0.1"]},
            "peers": [device("pixel", online=False)],
            "peers_truncated": False,
        },
        "serve": {
            "available": True,
            "targets": [{"host": f"{DNS}:443", "path": "/", "proxy": "http://127.0.0.1:8002"}],
            "funnel_hosts": [],
        },
        "checks": {
            "dns": {"name": DNS, "resolved": True, "addresses": ["100.64.0.1"], "error": None},
            "https": {
                "url": f"{URL}/api/health/live",
                "ok": True,
                "status": 200,
                "ms": 40,
                "error": None,
            },
        },
    }
    for path, value in changes.items():
        target = data
        keys = path.split("__")
        for key in keys[:-1]:
            target = target[key]
        target[keys[-1]] = value
    return data


@pytest.fixture
def status_file(tmp_path: Path) -> Path:
    return tmp_path / "network" / "status.json"


@pytest.fixture
def settings(tmp_path: Path, status_file: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN, URL}),
        NETWORK_STATUS_PATH=str(status_file),
        NETWORK_KNOWN_DEVICES="thinkpad,pixel",
    )


def write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")


def diag(report: dict[str, Any]) -> dict[str, str]:
    return {d["key"]: d["status"] for d in report["diagnostics"]}


@pytest.fixture
def admin(logged_in: Callable[..., TestClient]) -> TestClient:
    return logged_in("net-admin@example.com", role="admin")


# --- API --------------------------------------------------------------------------------------


def test_network_api_is_admin_only(
    client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    for path in ("/api/control/network", "/api/control/network/plan"):
        assert client.get(path).status_code == 401
    user = logged_in("net-user@example.com")
    for path in ("/api/control/network", "/api/control/network/plan"):
        assert user.get(path).status_code == 403


def test_network_api_has_no_write_operations() -> None:
    # Cambiar la red no se hace desde el backend (ADR-0053): solo lecturas.
    from nexaro_api.routers.control import router

    routes = [r for r in router.routes if getattr(r, "path", "").startswith("/api/control/network")]
    assert routes and all(r.methods <= {"GET", "HEAD"} for r in routes)


def test_healthy_private_network(admin: TestClient, status_file: Path, settings: Settings) -> None:
    write(status_file, snapshot())
    body = admin.get("/api/control/network").json()
    # Con HTTPS de Tailscale la cookie debe ser Secure (aquí el cliente de pruebas va por HTTP).
    assert diag(body)["cookies"] == "warning"
    body = {**body, **network.report(settings.model_copy(update={"cookie_secure": True}))}
    assert body["state"] == "ok"
    overview = body["overview"]
    assert overview["serve"] == "active" and overview["private_url"] == URL
    assert (
        overview["tailscale"] == "Running" and overview["devices"] == 2 and overview["online"] == 1
    )
    assert overview["local_url"] == "http://127.0.0.1:8002"
    assert all(status in ("ok", "info") for status in diag(body).values()), body["diagnostics"]
    names = [d["name"] for d in body["devices"]]
    assert names == ["thinkpad", "pixel"] and all(d["known"] for d in body["devices"])
    services = {s["name"]: s for s in body["services"]}
    assert services["NEXARO (API e interfaz)"]["private"] == URL
    assert services["Página de recuperación (controller)"]["local"] == "http://127.0.0.1:8005"
    assert services["Página de recuperación (controller)"]["private"] is None


def test_module_disabled_and_agent_without_data(
    admin: TestClient, settings: Settings, status_file: Path
) -> None:
    body = admin.get("/api/control/network").json()
    assert body["state"] == "no_data" and body["overview"] is None
    assert diag(body) == {"agent": "warning"}
    off = network.report(settings.model_copy(update={"network_status_path": ""}))
    assert off["state"] == "disabled" and diag(off) == {"agent": "unknown"}


def test_tailscale_not_installed(admin: TestClient, status_file: Path) -> None:
    write(
        status_file,
        snapshot(
            tailscale__installed=False,
            tailscale__backend_state=None,
            tailscale__self=None,
            tailscale__peers=[],
            serve__available=False,
            serve__targets=[],
            checks__dns=None,
            checks__https=None,
        ),
    )
    body = admin.get("/api/control/network").json()
    assert body["overview"]["tailscale"] == "not_installed" and body["devices"] == []
    assert diag(body)["tailscale"] == "warning"
    assert diag(body)["backend_local"] == "ok"  # el acceso local no depende de Tailscale


def test_tailscale_stopped(admin: TestClient, status_file: Path) -> None:
    write(
        status_file,
        snapshot(
            tailscale__backend_state="Stopped",
            serve__available=False,
            serve__targets=[],
            checks__https=None,
        ),
    )
    body = admin.get("/api/control/network").json()
    assert diag(body)["tailscale"] == "warning" and "funnel" not in diag(body)


def test_serve_disabled_means_local_only(admin: TestClient, status_file: Path) -> None:
    write(status_file, snapshot(serve__targets=[], checks__https=None))
    body = admin.get("/api/control/network").json()
    assert body["overview"]["serve"] == "off" and body["overview"]["private_url"] is None
    assert diag(body)["serve"] == "info" and "origins" not in diag(body)


def test_funnel_is_critical(admin: TestClient, status_file: Path) -> None:
    write(status_file, snapshot(serve__funnel_hosts=[f"{DNS}:443"]))
    body = admin.get("/api/control/network").json()
    assert body["overview"]["serve"] == "funnel" and diag(body)["funnel"] == "critical"


def test_serve_pointing_elsewhere_is_critical(admin: TestClient, status_file: Path) -> None:
    # El caso real que encontró la auditoría: 8001 es otro servicio en el ThinkPad.
    other = [{"host": f"{DNS}:443", "path": "/", "proxy": "http://127.0.0.1:8001"}]
    write(status_file, snapshot(serve__targets=other))
    body = admin.get("/api/control/network").json()
    assert body["overview"]["serve"] == "other" and diag(body)["serve"] == "critical"


def test_backend_unreachable_and_ollama_published(admin: TestClient, status_file: Path) -> None:
    write(
        status_file,
        snapshot(
            nexaro__health={
                "url": "http://127.0.0.1:8002/api/health/live",
                "ok": False,
                "status": None,
                "ms": 5000,
                "error": "Connection refused",
            },
            ollama=[{"name": "ollama", "published": True, "ports": "11434/tcp -> 0.0.0.0:11434"}],
            checks__https={
                "url": f"{URL}/api/health/live",
                "ok": False,
                "status": 502,
                "ms": 30,
                "error": None,
            },
        ),
    )
    body = admin.get("/api/control/network").json()
    d = diag(body)
    assert (
        d["backend_local"] == "critical"
        and d["ollama_private"] == "critical"
        and d["https"] == "critical"
    )


def test_unknown_device_and_missing_origin(
    admin: TestClient, status_file: Path, settings: Settings
) -> None:
    peers = [device("pixel"), device("portatil-desconocido")]
    write(status_file, snapshot(tailscale__peers=peers))
    body = admin.get("/api/control/network").json()
    flags = {d["name"]: d["known"] for d in body["devices"]}
    assert flags["portatil-desconocido"] is False and flags["pixel"] is True
    assert diag(body)["devices"] == "warning"
    plain = settings.model_copy(update={"allowed_origins": frozenset({ORIGIN})})
    report = network.report(plain)
    assert diag(report)["origins"] == "warning" and diag(report)["cookies"] == "warning"


def test_devices_use_the_tailnet_name_not_the_system_host_name(
    admin: TestClient, status_file: Path
) -> None:
    """Windows da el HostName en mayúsculas y Android el modelo: manda el nombre de MagicDNS."""
    me = device("thinkpad", is_self=True) | {"name": "THINKPAD-SYS"}
    phone = device("pixel") | {"name": "2306EPN60G"}
    write(status_file, snapshot(tailscale__self=me, tailscale__peers=[phone]))
    body = admin.get("/api/control/network").json()
    found = {d["name"]: (d["host"], d["known"]) for d in body["devices"]}
    assert found == {"thinkpad": ("THINKPAD-SYS", True), "pixel": ("2306EPN60G", True)}
    assert body["overview"]["node"] == "thinkpad"
    assert diag(body)["devices"] == "ok"
    assert not [a for a in body["alerts"] if a["rule"] == "network_unknown_device"]


def test_stale_and_invalid_snapshots(
    admin: TestClient, status_file: Path, settings: Settings
) -> None:
    write(status_file, snapshot(generated_at="2026-12-01T00:00:00Z"))
    body = admin.get("/api/control/network").json()
    assert body["state"] == "stale" and diag(body)["agent"] == "warning"
    for bad in (
        "no es json",
        json.dumps({"schema": 99}),
        json.dumps(snapshot(nexaro__port="8002")),
    ):
        write(status_file, bad)
        body = admin.get("/api/control/network").json()
        assert body["state"] == "invalid" and body["overview"] is None, bad
    write(status_file, "x" * (network.MAX_BYTES + 1))
    assert network.load(str(status_file), 180)["state"] == "invalid"


def test_unknown_fields_never_reach_the_api(admin: TestClient, status_file: Path) -> None:
    data = snapshot()
    data["tailscale"]["peers"][0]["PublicKey"] = "nodekey:secreto"
    data["extra"] = {"token": "tskey-secreto"}
    write(status_file, data)
    raw = admin.get("/api/control/network").text
    assert "secreto" not in raw and "nodekey" not in raw


def test_operations_journal_is_shown_newest_first(admin: TestClient, status_file: Path) -> None:
    write(status_file, snapshot())
    lines = [
        {
            "ts": "2026-12-07T21:00:00Z",
            "action": "install-task",
            "result": "ok",
            "detail": "cada 1 min",
            "host": "THINKPAD",
        },
        "línea rota",
        {
            "ts": "2026-12-07T21:05:00Z",
            "action": "enable",
            "result": "ok",
            "detail": f"{URL} -> 127.0.0.1:8002",
            "host": "THINKPAD",
        },
    ]
    (status_file.parent / "operations.jsonl").write_text(
        "\n".join(json.dumps(x) if isinstance(x, dict) else x for x in lines), encoding="utf-8"
    )
    ops = admin.get("/api/control/network").json()["operations"]
    assert [o["action"] for o in ops] == ["enable", "install-task"]


def test_plan_uses_the_real_port_and_marks_progress(admin: TestClient, status_file: Path) -> None:
    write(status_file, snapshot(serve__targets=[], checks__https=None))
    steps = admin.get("/api/control/network/plan").json()["steps"]
    by_title = {s["title"]: s for s in steps}
    assert by_title["Programar el agente de estado (cada minuto)"]["done"] is True
    publish = by_title["Publicar NEXARO solo en la tailnet (Serve, nunca Funnel)"]
    assert publish["done"] is False and "enable -Apply" in publish["command"]
    assert "127.0.0.1:8002" in publish["note"]
    assert not any("funnel" in (s["command"] or "").lower() for s in steps)


def test_monitor_opens_and_resolves_network_alerts(
    app: Any, client: TestClient, settings: Settings, status_file: Path
) -> None:
    ctx = app.state.ctx
    sample = {
        "cpu_percent": None,
        "memory_percent": None,
        "disk_percent": None,
        "latency_p95_ms": None,
        "requests_total": 0,
        "errors_5xx": 0,
    }
    database = Database(settings.database_path)

    def active() -> dict[str, str]:
        return {
            a["rule"]: a["severity"]
            for a in alerts.list_alerts(database, "active")
            if a["rule"].startswith("network_")
        }

    write(
        status_file,
        snapshot(
            serve__funnel_hosts=[f"{DNS}:443"],
            ollama=[{"name": "ollama", "published": True, "ports": "x"}],
        ),
    )
    alerts.apply(database, findings(ctx, sample, None, []), now=time.time())
    assert active() == {"network_funnel": "critical", "network_ollama_exposed": "critical"}
    write(status_file, snapshot())
    alerts.apply(database, findings(ctx, sample, None, []), now=time.time())
    assert active() == {}
    write(status_file, snapshot(generated_at="2026-12-01T00:00:00Z"))
    alerts.apply(database, findings(ctx, sample, None, []), now=time.time())
    assert active() == {"network_agent": "warning"}
