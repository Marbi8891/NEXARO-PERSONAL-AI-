"""Control del ciclo de vida desde el Control Center: backend -> socket -> controller (ADR-0052).

El controller es el real (mismo protocolo, mismo cerrojo y misma verificación), pero el Docker
de debajo es falso: parar contenedores reales en una prueba no es seguro.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from products.control_center.controller import Config, Journal, Lifecycle, Service, bind
from tests.conftest import ORIGIN, audit_actions
from tests.control_fakes import FakeClock, FakeDocker

HEADERS = {"Origin": ORIGIN}
SERVICES = ("ollama", "nexaro-executor", "nexaro-backend")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        CONTROLLER_SOCKET=str(tmp_path / "controller.sock"),
        CONTROLLER_ACTION_TIMEOUT=30,
    )


@pytest.fixture
def docker() -> FakeDocker:
    return FakeDocker(list(SERVICES))


@pytest.fixture
def controller(settings: Settings, docker: FakeDocker, tmp_path: Path) -> Iterator[Lifecycle]:
    backups = tmp_path / "backups"
    folder = backups / "nexaro-20261207-013604-pre-update"
    folder.mkdir(parents=True)
    (folder / "nexaro.db").write_bytes(b"db")
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(b'db').hexdigest()}  nexaro.db\n")
    config = Config(
        socket_path=Path(settings.controller_socket),
        peer_uid=os.getuid(),
        services=SERVICES,
        self_name="nexaro-controller",
        state_dir=tmp_path,
        port=0,
        backups_dir=backups,
        action_timeout=30.0,
    )
    clock = FakeClock()
    lifecycle = Lifecycle(
        config, docker, Journal(tmp_path / "journal.jsonl"), sleep=clock.sleep, clock=clock
    )  # type: ignore[arg-type]
    service = Service(config, lifecycle)
    server = bind(config.socket_path)
    threading.Thread(target=service.serve_forever, args=(server,), daemon=True).start()
    yield lifecycle
    server.close()


@pytest.fixture
def admin(logged_in: Callable[..., TestClient], controller: Lifecycle) -> TestClient:
    return logged_in("sys-admin@example.com", role="admin")


def _act(client: TestClient, **body: Any) -> Any:
    return client.post("/api/control/system/actions", json=body, headers=HEADERS)


def test_system_status_and_journal(admin: TestClient) -> None:
    body = admin.get("/api/control/system").json()
    assert body["configured"] is True and body["status"]["docker"] is True
    assert [s["name"] for s in body["status"]["services"]] == list(SERVICES)
    assert body["confirm_word"] == "CONFIRMAR"


def test_destructive_actions_need_typed_confirmation(admin: TestClient, docker: FakeDocker) -> None:
    for action in ("stop", "restart"):
        assert _act(admin, action=action, service="ollama").status_code == 422
        assert _act(admin, action=action, service="ollama", confirm="si").status_code == 422
    assert _act(admin, action="shutdown").status_code == 422
    assert docker.calls == []


def test_stop_and_start_check_the_real_state_and_are_audited(
    admin: TestClient, docker: FakeDocker, database: Database
) -> None:
    stopped = _act(admin, action="stop", service="ollama", confirm="CONFIRMAR").json()
    assert stopped["ok"] is True and stopped["results"][0]["state"] == "exited"
    assert docker.containers["ollama"]["state"] == "exited"
    started = _act(admin, action="start", service="ollama").json()
    assert started["ok"] is True and started["results"][0]["health"] == "healthy"
    actions = audit_actions(database)
    assert (
        actions.count("control.system.request") == 2 and actions.count("control.system.action") == 2
    )
    journal = admin.get("/api/control/system").json()["journal"]
    assert journal[0]["event"] == "finished" and journal[0]["actor"] == "sys-admin@example.com"


def test_shutdown_and_startup_full_platform(admin: TestClient, docker: FakeDocker) -> None:
    down = _act(admin, action="shutdown", confirm="CONFIRMAR").json()
    assert down["ok"] is True and all(c["state"] == "exited" for c in docker.containers.values())
    up = _act(admin, action="startup").json()
    assert up["ok"] is True and all(c["health"] == "healthy" for c in docker.containers.values())
    assert [r["name"] for r in up["results"]] == list(SERVICES)


def test_partial_failure_is_reported(admin: TestClient, docker: FakeDocker) -> None:
    docker.fail[("stop", "nexaro-executor")] = 500
    body = _act(admin, action="shutdown", confirm="CONFIRMAR").json()
    assert body["ok"] is False and body["partial"] is True
    failed = [r for r in body["results"] if not r["ok"]]
    assert [r["name"] for r in failed] == ["nexaro-executor"]


def test_disallowed_service_and_bad_input(admin: TestClient, docker: FakeDocker) -> None:
    assert _act(admin, action="start", service="nexaro-controller").status_code == 422
    assert _act(admin, action="start", service="postgres").status_code == 422
    assert _act(admin, action="start", service="ollama; rm -rf /").status_code == 422
    assert _act(admin, action="exec", service="ollama").status_code == 422
    assert docker.calls == []


def test_concurrent_operation_is_409(admin: TestClient, controller: Lifecycle) -> None:
    controller._lock.acquire()
    try:
        assert _act(admin, action="start", service="ollama").status_code == 409
    finally:
        controller._lock.release()


def test_controller_down_is_503_and_audited(
    admin: TestClient, settings: Settings, database: Database
) -> None:
    Path(settings.controller_socket).unlink()
    assert _act(admin, action="start", service="ollama").status_code == 503
    assert admin.get("/api/control/system").json()["status"] is None
    with database.connect() as db:
        row = db.execute(
            "SELECT outcome FROM audit_events WHERE action = 'control.system.action' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row["outcome"] == "failure"


def test_non_admin_and_missing_origin_cannot_act(
    admin: TestClient, logged_in: Callable[..., TestClient], docker: FakeDocker
) -> None:
    user = logged_in("sys-user@example.com")
    assert (
        user.post(
            "/api/control/system/actions", json={"action": "startup"}, headers=HEADERS
        ).status_code
        == 403
    )
    assert admin.post("/api/control/system/actions", json={"action": "startup"}).status_code == 403
    assert docker.calls == []


def test_container_logs_and_stats_through_controller(admin: TestClient, docker: FakeDocker) -> None:
    docker.log_lines = [
        {
            "ts": "2026-12-07T10:00:00.000000000Z",
            "stream": "stdout",
            "text": json.dumps(
                {
                    "level": "ERROR",
                    "logger": "nexaro.chat",
                    "message": "fallo token=abc123",
                    "request_id": "r1",
                }
            ),
        },
        {"ts": "2026-12-07T10:00:01.000000000Z", "stream": "stderr", "text": "aviso en stderr"},
    ]
    body = admin.get("/api/control/logs?source=container:nexaro-backend").json()
    assert "container:nexaro-backend" in body["sources"]
    error = next(e for e in body["entries"] if e["level"] == "ERROR")
    assert error["request_id"] == "r1" and "abc123" not in error["message"]
    only_errors = admin.get("/api/control/logs?source=container:nexaro-backend&level=ERROR").json()
    assert len(only_errors["entries"]) == 1
    assert admin.get("/api/control/logs?source=container:nexaro-controller").status_code == 404
    stats = {s["name"]: s for s in admin.get("/api/control/system/stats").json()["stats"]}
    assert stats["ollama"]["memory_percent"] == 50.0


def test_overview_includes_containers_and_backups_history(
    admin: TestClient, database: Database
) -> None:
    services = {s["name"]: s for s in admin.get("/api/control/overview").json()["services"]}
    assert services["controller"]["status"] == "ok"
    assert services["container:ollama"]["status"] == "ok"
    backups = admin.get("/api/control/backups").json()
    assert backups["history"][0]["name"] == "nexaro-20261207-013604-pre-update"
    verified = admin.post(
        "/api/control/backups/nexaro-20261207-013604-pre-update/verify", headers=HEADERS
    )
    assert verified.status_code == 200 and verified.json()["ok"] is True
    assert "control.backup.verify" in audit_actions(database)
    assert admin.post("/api/control/backups/../x/verify", headers=HEADERS).status_code in (404, 422)
