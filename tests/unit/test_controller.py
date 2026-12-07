"""Servicio `controller` (ADR-0052): lista cerrada, cerrojo, timeouts, verificación del estado
real, fallos parciales, diario, logs redactados, backups y página de recuperación."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from products.control_center.controller import (
    Config,
    Journal,
    Lifecycle,
    Rejected,
    Service,
    list_backups,
    load_token,
    recovery_handler,
    verify_backup,
)
from tests.control_fakes import FakeClock, FakeDocker

SERVICES = ("ollama", "nexaro-executor", "nexaro-backend")


def _config(tmp_path: Path, **kwargs: Any) -> Config:
    defaults: dict[str, Any] = {
        "socket_path": tmp_path / "c.sock",
        "peer_uid": os.getuid(),
        "services": SERVICES,
        "self_name": "nexaro-controller",
        "state_dir": tmp_path,
        "port": 0,
        "backups_dir": tmp_path / "backups",
        "action_timeout": 30.0,
        "allowed_origins": frozenset({"http://127.0.0.1:8003"}),
    }
    return Config(**{**defaults, **kwargs})


def _lifecycle(
    tmp_path: Path, docker: FakeDocker | None = None, **kwargs: Any
) -> tuple[Lifecycle, FakeDocker, FakeClock]:
    docker = docker or FakeDocker(list(SERVICES))
    clock = FakeClock()
    lifecycle = Lifecycle(
        _config(tmp_path, **kwargs),
        docker,
        Journal(tmp_path / "journal.jsonl"),  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
    )
    return lifecycle, docker, clock


def test_only_allowlisted_services_and_actions(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    for service in ("nexaro-controller", "postgres", "../etc", "ollama; rm -rf /"):
        with pytest.raises(Rejected) as exc:
            lifecycle.act("stop", service, "admin", "test")
        assert exc.value.code == "service_not_allowed"
    with pytest.raises(Rejected):
        lifecycle.act("exec", "ollama", "admin", "test")
    with pytest.raises(Rejected):
        lifecycle.act("shutdown", "ollama", "admin", "test")  # shutdown no admite servicio
    assert docker.calls == []


def test_config_rejects_self_or_bad_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTROLLER_SERVICES", "ollama,nexaro-controller")
    with pytest.raises(SystemExit):
        Config.from_env()
    monkeypatch.setenv("CONTROLLER_SERVICES", "ollama,bad name")
    with pytest.raises(SystemExit):
        Config.from_env()
    monkeypatch.setenv("CONTROLLER_SERVICES", " ollama , nexaro-backend ")
    assert Config.from_env().services == ("ollama", "nexaro-backend")


def test_start_waits_for_the_real_healthy_state(tmp_path: Path) -> None:
    lifecycle, docker, clock = _lifecycle(tmp_path)
    docker.containers["nexaro-backend"].update(state="exited", health=None)
    result = lifecycle.act("start", "nexaro-backend", "admin@x", "test")
    assert result["ok"] is True and result["results"][0]["health"] == "healthy"
    assert clock.now >= 1  # tuvo que esperar a que el healthcheck pasara a healthy


def test_timeout_is_reported_not_hidden(tmp_path: Path) -> None:
    lifecycle, docker, clock = _lifecycle(tmp_path, action_timeout=10.0)
    docker.never_healthy.add("ollama")
    result = lifecycle.act("restart", "ollama", "admin", "test")
    assert result["ok"] is False and result["results"][0]["error"] == "timeout"
    assert 10 <= clock.now <= 12


def test_unhealthy_fails_fast_instead_of_waiting_for_the_timeout(tmp_path: Path) -> None:
    # Encontrado en el e2e con Docker real: `unhealthy` es definitivo y no debe agotar el plazo.
    lifecycle, docker, clock = _lifecycle(tmp_path, action_timeout=120.0)
    docker.unhealthy.add("ollama")
    result = lifecycle.act("restart", "ollama", "admin", "test")
    assert result["ok"] is False and result["results"][0]["error"] == "no_sano"
    assert clock.now < 5


def test_a_container_that_dies_right_after_start_is_not_reported_as_started(
    tmp_path: Path,
) -> None:
    # Encontrado en el e2e con Docker real: sin healthcheck, «running» justo tras arrancar no
    # prueba nada. Sin política de reinicio el fallo es inmediato; con ella, se espera al plazo.
    lifecycle, docker, clock = _lifecycle(tmp_path, action_timeout=20.0)
    docker.containers["ollama"].update(state="exited", health=None)
    docker.crashes.add("ollama")
    docker.no_restart_policy.add("ollama")
    result = lifecycle.act("start", "ollama", "admin", "test")
    assert result["ok"] is False and result["results"][0]["error"] == "no_arranca"
    assert clock.now < 2
    docker.no_restart_policy.clear()
    result = lifecycle.act("start", "ollama", "admin", "test")
    assert result["ok"] is False and result["results"][0]["error"] == "no_arranca"


def test_running_without_healthcheck_must_stay_up_before_counting_as_started(
    tmp_path: Path,
) -> None:
    lifecycle, docker, clock = _lifecycle(tmp_path, settle_seconds=3.0)
    docker.containers["ollama"].update(state="exited", health=None)
    docker.unhealthy.clear()
    lifecycle.docker.start = lambda name: docker.containers[name].update(  # type: ignore[method-assign]
        state="running", health=None
    )
    result = lifecycle.act("start", "ollama", "admin", "test")
    assert result["ok"] is True and clock.now >= 3


def test_docker_error_is_reported(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    docker.fail[("stop", "ollama")] = 500
    result = lifecycle.act("stop", "ollama", "admin", "test")
    assert result["ok"] is False and "docker 500" in result["results"][0]["error"]


def test_shutdown_stops_in_reverse_order_and_reports_partial_failure(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    docker.fail[("stop", "nexaro-executor")] = 500
    result = lifecycle.act("shutdown", None, "admin", "test")
    assert docker.calls == [
        ("stop", "nexaro-backend"),
        ("stop", "nexaro-executor"),
        ("stop", "ollama"),
    ]
    assert result["ok"] is False and result["partial"] is True
    assert [r["ok"] for r in result["results"]] == [True, False, True]


def test_startup_follows_dependency_order_and_stops_the_chain_on_failure(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    for c in docker.containers.values():
        c.update(state="exited", health=None)
    docker.fail[("start", "nexaro-executor")] = 500
    result = lifecycle.act("startup", None, "admin", "test")
    assert docker.calls == [("start", "ollama"), ("start", "nexaro-executor")]
    assert [r["name"] for r in result["results"]] == list(SERVICES)
    assert result["results"][2]["error"].startswith("omitido")
    assert result["partial"] is True


def test_recover_starts_stopped_restarts_unhealthy_and_leaves_healthy(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    assert lifecycle.act("recover", "ollama", "a", "t")["results"][0]["note"] == "ya estaba sano"
    docker.containers["ollama"]["health"] = "unhealthy"
    lifecycle.act("recover", "ollama", "a", "t")
    docker.containers["nexaro-backend"].update(state="exited", health=None)
    lifecycle.act("recover", "nexaro-backend", "a", "t")
    assert docker.calls == [("restart", "ollama"), ("start", "nexaro-backend")]


def test_concurrent_actions_are_rejected_as_busy(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    docker.block = threading.Event()
    first = threading.Thread(target=lifecycle.act, args=("stop", "ollama", "a", "t"))
    first.start()
    while not docker.calls:
        pass
    assert lifecycle.status()["busy"]["action"] == "stop"
    with pytest.raises(Rejected) as exc:
        lifecycle.act("start", "nexaro-backend", "b", "t")
    assert exc.value.code == "busy"
    docker.block.set()
    first.join(5)
    assert lifecycle.status()["busy"] is None


def test_journal_records_request_and_result_and_rotates(tmp_path: Path) -> None:
    lifecycle, _, _ = _lifecycle(tmp_path)
    lifecycle.act("restart", "ollama", "admin@x", "control-center")
    entries = lifecycle.journal.tail()
    assert [e["event"] for e in entries] == ["finished", "requested"]
    assert entries[0]["ok"] is True and entries[1]["actor"] == "admin@x"
    journal = Journal(tmp_path / "big.jsonl")
    journal.MAX_BYTES = 200  # type: ignore[misc]
    for i in range(20):
        journal.write({"event": "x", "i": i})
    assert (tmp_path / "big.jsonl.1").exists() and journal.tail(1)[0]["i"] == 19


def test_container_logs_are_scrubbed_and_validated(tmp_path: Path) -> None:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    docker.log_lines = [
        {"ts": "2026-12-07T10:00:00Z", "stream": "stdout", "text": "login password=hunter2 ok"}
    ]
    [line] = lifecycle.logs("ollama", 50, None)
    assert "hunter2" not in line["text"]
    with pytest.raises(Rejected):
        lifecycle.logs("nexaro-controller", 10, None)
    with pytest.raises(Rejected):
        lifecycle.logs("ollama", 10, "ayer")


def test_stats_from_docker(tmp_path: Path) -> None:
    lifecycle, _, _ = _lifecycle(tmp_path)
    stats = {s["name"]: s for s in lifecycle.stats()}
    assert stats["ollama"]["cpu_percent"] == 40.0  # 100/1000 * 4 CPU
    assert stats["ollama"]["memory_bytes"] == 500 and stats["ollama"]["memory_percent"] == 50.0


def _backup(root: Path, name: str, corrupt: bool = False) -> Path:
    folder = root / name
    (folder / "config").mkdir(parents=True)
    (folder / "nexaro.db").write_bytes(b"db")
    manifest = {
        "created_at": "2026-12-07T01:36:04Z",
        "reason": "pre-update",
        "database": {"schema_version": 24},
    }
    (folder / "manifest.json").write_text(json.dumps(manifest))
    digest = hashlib.sha256(b"db").hexdigest()
    (folder / "SHA256SUMS").write_text(f"{digest}  nexaro.db\n")
    if corrupt:
        (folder / "nexaro.db").write_bytes(b"otro")
    return folder


def test_backups_are_listed_and_verified(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    _backup(root, "nexaro-20261207-013604-pre-update")
    _backup(root, "nexaro-20261206-000000-daily", corrupt=True)
    (root / "otra-cosa").mkdir()
    items = list_backups(root)
    assert [b["name"] for b in items] == [
        "nexaro-20261207-013604-pre-update",
        "nexaro-20261206-000000-daily",
    ]
    assert items[0]["schema_version"] == 24 and "base de datos" in items[0]["components"]
    assert verify_backup(root, "nexaro-20261207-013604-pre-update")["ok"] is True
    bad = verify_backup(root, "nexaro-20261206-000000-daily")
    assert bad["ok"] is False and "suma distinta" in bad["problems"][0]
    for name in ("../etc", "nexaro-../../x", "otra-cosa"):
        with pytest.raises(Rejected):
            verify_backup(root, name)
    assert list_backups(None) is None


def test_checksum_file_cannot_point_outside_the_backup(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    folder = _backup(root, "nexaro-evil")
    (folder / "SHA256SUMS").write_text(f"{'0' * 64}  ../../etc/passwd\n")
    result = verify_backup(root, "nexaro-evil")
    assert result["ok"] is False and "fuera de la copia" in result["problems"][0]


def test_peer_uid_is_enforced(tmp_path: Path) -> None:
    import socket as socket_module

    from products.agent_runtime import executor_client
    from products.control_center.controller import bind

    lifecycle, _, _ = _lifecycle(tmp_path, peer_uid=os.getuid() + 999)
    service = Service(lifecycle.config, lifecycle)
    server = bind(tmp_path / "c.sock")
    thread = threading.Thread(
        target=lambda: service.serve_connection(server.accept()[0]), daemon=True
    )
    thread.start()
    with pytest.raises(executor_client.ExecutorRejected) as exc:
        executor_client.call(str(tmp_path / "c.sock"), {"op": "status"}, timeout=5)
    assert exc.value.code == "forbidden"
    server.close()
    assert isinstance(socket_module.AF_UNIX, int)


@pytest.fixture
def recovery(tmp_path: Path) -> Any:
    lifecycle, docker, _ = _lifecycle(tmp_path)
    for c in docker.containers.values():
        c.update(state="exited", health=None)
    token = load_token(tmp_path)
    assert (tmp_path / "token").stat().st_mode & 0o777 == 0o600
    assert load_token(tmp_path) == token  # estable entre arranques
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), recovery_handler(lifecycle, token, lifecycle.config)
    )
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], token, docker, lifecycle
    server.shutdown()


def _post(port: int, body: str, origin: str | None = "http://127.0.0.1:8003") -> tuple[int, str]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    # El puerto de la prueba es efímero; el Host es el que vería el navegador en 127.0.0.1:8003.
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Host": "127.0.0.1:8003"}
    if origin:
        headers["Origin"] = origin
    connection.request("POST", "/startup", body=body, headers=headers)
    response = connection.getresponse()
    return response.status, response.read().decode()


def test_recovery_page_shows_status_and_starts_only_with_token(recovery: Any) -> None:
    port, token, docker, lifecycle = recovery
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request("GET", "/", headers={"Host": "127.0.0.1:8003"})
    response = connection.getresponse()
    page = response.read().decode()
    assert response.status == 200 and "nexaro-backend" in page and "exited" in page
    assert "default-src 'none'" in response.getheader("Content-Security-Policy")
    assert token not in page

    assert _post(port, f"token={token}", origin=None)[0] == 403
    assert _post(port, f"token={token}", origin="https://evil.example")[0] == 403
    status, page = _post(port, "token=incorrecto")
    assert status == 403 and docker.calls == []
    assert lifecycle.journal.tail(1)[0]["event"] == "recovery_denied"

    status, page = _post(port, f"token={token}")
    assert status == 200 and "Plataforma arrancada" in page
    assert [c[0] for c in docker.calls] == ["start", "start", "start"]
    assert all(c["state"] == "running" for c in docker.containers.values())


def test_recovery_page_rejects_foreign_host_headers(recovery: Any) -> None:
    # DNS rebinding: una web externa que apunte su dominio a 127.0.0.1 llega con su propio Host.
    port, token, docker, _ = recovery
    for method, path in (("GET", "/status.json"), ("GET", "/"), ("POST", "/startup")):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        headers = {"Host": "evil.example:8003", "Origin": "http://127.0.0.1:8003"}
        connection.request(method, path, body=f"token={token}", headers=headers)
        assert connection.getresponse().status == 421, path
    assert docker.calls == []


def test_recovery_page_rate_limits_token_attempts(recovery: Any) -> None:
    port, _, _, _ = recovery
    codes = [_post(port, "token=x")[0] for _ in range(6)]
    assert codes == [403] * 5 + [429]
