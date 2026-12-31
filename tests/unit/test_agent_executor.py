"""Servicio ejecutor (APEX M3, opción B): protocolo, validación, uid del llamante, Landlock por
ejecución y atestación que bloquea toda ejecución si el sandbox no se puede demostrar."""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from nexaro_core import ipc
from products.agent_runtime import executor as executor_module
from products.agent_runtime import executor_client
from products.agent_runtime.executor import (
    Attestation,
    Executor,
    ExecutorConfig,
    Rejected,
    bind,
)
from products.agent_runtime.process import landlock_abi
from products.agent_runtime.workspaces import workspace_key
from tests.agent_sandbox import EXTRA_READ_ONLY, SEARCH_PATH

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="solo POSIX"),
    pytest.mark.skipif(landlock_abi() < 1, reason="el kernel no ofrece Landlock"),
]

VERIFIED = Attestation({"test": True})


def _config(tmp_path: Path, **kwargs: Any) -> ExecutorConfig:
    root = tmp_path / "workspaces"
    root.mkdir(exist_ok=True)
    return ExecutorConfig(
        workspace_root=root,
        socket_path=tmp_path / "executor.sock",
        peer_uid=os.getuid(),
        search_path=SEARCH_PATH,
        extra_read_only=EXTRA_READ_ONLY,
        **kwargs,
    )


def _workspace(config: ExecutorConfig, owner: str = "alice", project: str = "p1") -> Path:
    path = config.workspace_root / workspace_key(owner, project)
    path.mkdir(exist_ok=True)
    return path


def _run(executor: Executor, key: str, argv: list[str], **limits: Any) -> dict[str, Any]:
    request = {"v": 1, "op": "run", "workspace": key, "argv": argv, "limits": limits}
    return executor.handle(request)["result"]


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[ExecutorConfig, Executor]]:
    config = _config(tmp_path)
    executor = Executor(config, VERIFIED)
    server = bind(config.socket_path)
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                executor.serve_connection(conn)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    yield config, executor
    stop.set()
    server.close()


def test_socket_round_trip_runs_python_in_the_workspace(served: Any) -> None:
    config, _ = served
    workspace = _workspace(config)
    (workspace / "hola.py").write_text("print('hola desde el workspace')\n")
    key = workspace_key("alice", "p1")
    result = executor_client.run(
        str(config.socket_path),
        workspace_key=key,
        argv=["python3", "./hola.py"],
        timeout_seconds=20,
        max_output_bytes=4096,
    )
    assert result.exit_code == 0 and result.stdout == b"hola desde el workspace\n"
    status = executor_client.status(str(config.socket_path))
    assert status == {"verified": True, "checks": {"test": True}}
    assert oct((config.socket_path.stat().st_mode) & 0o777) == "0o660"


def test_job_cannot_reach_another_workspace(tmp_path: Path) -> None:
    config = _config(tmp_path)
    mine = _workspace(config, "alice", "p1")
    other = _workspace(config, "bob", "p1")
    (other / "secret.txt").write_text("de bob")
    code = (
        "import os\n"
        f"for t in [{str(other / 'secret.txt')!r}, {str(config.workspace_root)!r}]:\n"
        "    try:\n"
        "        (os.listdir(t) if os.path.isdir(t) else open(t).read()); print('LEAK', t)\n"
        "    except OSError: print('denied')\n"
        "open('out.txt', 'w').write('ok')\n"
    )
    (mine / "probe.py").write_text(code)
    result = _run(
        Executor(config, VERIFIED), workspace_key("alice", "p1"), ["python3", "./probe.py"]
    )
    assert result["exit_code"] == 0
    import base64

    assert base64.b64decode(result["stdout"]) == b"denied\ndenied\n"
    assert (mine / "out.txt").read_text() == "ok"
    assert (mine / "out.txt").stat().st_mode & 0o777 == 0o660  # el grupo del backend lo lee


def test_every_run_is_refused_without_a_verified_sandbox(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _workspace(config)
    executor = Executor(config, Attestation({"no_network": False, "landlock_enforced": True}))
    with pytest.raises(Rejected) as excinfo:
        _run(executor, workspace_key("alice", "p1"), ["python3", "-c", "print(1)"])
    assert excinfo.value.code == "sandbox_not_verified"
    assert executor.handle({"v": 1, "op": "status"})["status"]["verified"] is False
    assert Attestation({}).ok is False  # sin comprobaciones no hay atestación


def test_foreign_uid_is_rejected(served: Any) -> None:
    config, executor = served
    object.__setattr__(
        executor,
        "config",
        ExecutorConfig(
            workspace_root=config.workspace_root,
            socket_path=config.socket_path,
            peer_uid=os.getuid() + 12345,
            search_path=SEARCH_PATH,
            extra_read_only=EXTRA_READ_ONLY,
        ),
    )
    with pytest.raises(executor_client.ExecutorRejected) as excinfo:
        executor_client.status(str(config.socket_path))
    assert excinfo.value.code == "forbidden"


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ({"ok": False, "error": "forbidden"}, executor_client.ExecutorRejected),
        (None, executor_client.ExecutorUnavailable),
    ],
)
def test_server_that_closes_before_the_request_is_sent(
    reply: dict[str, Any] | None,
    expected: type[Exception],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El servidor rechaza por uid sin leer la petición: el envío falla con EPIPE, pero la
    respuesta ya ha llegado y es la que cuenta. Sin respuesta, sigue siendo «no disponible»."""
    server = bind(tmp_path / "early.sock")
    closed = threading.Event()
    sends: list[dict[str, Any]] = []

    def reject() -> None:
        conn, _ = server.accept()
        with conn:
            if reply is not None:
                ipc.send_message(conn, reply, 1024)
        closed.set()

    def send_after_close(sock: socket.socket, payload: dict[str, Any], limit: int) -> None:
        sends.append(payload)
        assert closed.wait(5)
        ipc.send_message(sock, payload, limit)

    monkeypatch.setattr(executor_client, "send_message", send_after_close)
    thread = threading.Thread(target=reject, daemon=True)
    thread.start()
    try:
        with pytest.raises(expected) as excinfo:
            executor_client.status(str(tmp_path / "early.sock"))
    finally:
        thread.join(5)
        server.close()
    if isinstance(excinfo.value, executor_client.ExecutorRejected):
        assert excinfo.value.code == "forbidden"
    assert len(sends) == 1  # nunca se reenvía: una ejecución no puede repetirse


@pytest.mark.parametrize(
    ("request_patch", "code"),
    [
        ({"v": 2}, "bad_version"),
        ({"op": "shell"}, "bad_op"),
        ({"workspace": "../etc"}, "bad_workspace"),
        ({"workspace": "a" * 64}, "workspace_not_found"),
        ({"argv": []}, "bad_argv"),
        ({"argv": "python3 -c 1"}, "bad_argv"),
        ({"argv": ["sh", "-c", "id"]}, "program_not_allowed"),
        ({"argv": ["/usr/bin/python3", "-c", "1"]}, "program_not_allowed"),
        ({"argv": ["python3", "a\x00b"]}, "bad_argv"),
        ({"limits": {"timeout_seconds": 10_000}}, "bad_limits"),
        ({"limits": {"timeout_seconds": 0}}, "bad_limits"),
        ({"limits": {"max_output_bytes": 10**9}}, "bad_limits"),
        ({"limits": {"timeout_seconds": "x"}}, "bad_limits"),
    ],
)
def test_invalid_requests_are_rejected(
    tmp_path: Path, request_patch: dict[str, Any], code: str
) -> None:
    config = _config(tmp_path)
    _workspace(config)
    request = {
        "v": 1,
        "op": "run",
        "workspace": workspace_key("alice", "p1"),
        "argv": ["python3", "-c", "print(1)"],
        "limits": {"timeout_seconds": 5},
        **request_patch,
    }
    with pytest.raises(Rejected) as excinfo:
        Executor(config, VERIFIED).handle(request)
    assert excinfo.value.code == code


def test_symlinked_workspace_is_not_followed(tmp_path: Path) -> None:
    config = _config(tmp_path)
    target = tmp_path / "outside"
    target.mkdir()
    (config.workspace_root / workspace_key("eve", "p")).symlink_to(target)
    with pytest.raises(Rejected) as excinfo:
        _run(Executor(config, VERIFIED), workspace_key("eve", "p"), ["python3", "-c", "1"])
    assert excinfo.value.code == "workspace_not_found"


def test_limits_apply_through_the_executor(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _workspace(config)
    key = workspace_key("alice", "p1")
    executor = Executor(config, VERIFIED)
    flood = _run(
        executor, key, ["python3", "-c", "while True: print('x' * 100)"], max_output_bytes=1000
    )
    assert flood["truncated"] is True and flood["exit_code"] is None
    slow = _run(executor, key, ["python3", "-c", "import time; time.sleep(30)"], timeout_seconds=1)
    assert slow["timed_out"] is True


def test_environment_does_not_leak_backend_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NEXARO_SECRET_FOR_TEST", "s3cr3t")
    config = _config(tmp_path)
    _workspace(config)
    result = _run(
        Executor(config, VERIFIED),
        workspace_key("alice", "p1"),
        ["python3", "-c", "import os; print(sorted(os.environ))"],
    )
    import base64

    out = base64.b64decode(result["stdout"])
    assert b"NEXARO_SECRET_FOR_TEST" not in out and b"TMPDIR" in out


def test_probe_passes_with_landlock_and_fails_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    assert executor_module._landlock_enforced(config) is True

    real = executor_module.run_bounded

    def without_landlock(*args: Any, **kwargs: Any) -> Any:
        kwargs["fs_policy"] = None
        return real(*args, **kwargs)

    monkeypatch.setattr(executor_module, "run_bounded", without_landlock)
    assert executor_module._landlock_enforced(config) is False


def test_attestation_reports_each_check(tmp_path: Path) -> None:
    checks = executor_module.attest(_config(tmp_path, forbidden_paths=(str(tmp_path),))).checks
    assert set(checks) == {
        "not_root",
        "uid_differs_from_backend",
        "no_network",
        "no_data_volume",
        "workspace_root_is_dir",
        "landlock_enforced",
    }
    assert checks["uid_differs_from_backend"] is False  # peer_uid = el propio uid del test
    assert checks["no_data_volume"] is False
    assert checks["landlock_enforced"] is True


def test_stale_socket_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "s.sock"
    first = bind(path)
    first.close()
    second = bind(path)
    second.close()
    with pytest.raises(OSError), socket.socket(socket.AF_UNIX) as client:
        client.connect(str(path))


def test_empty_image_directory_is_not_a_data_volume(tmp_path: Path) -> None:
    # La imagen crea /data vacío para el backend: en el ejecutor no expone nada (fallo real del
    # 2026-12-07: la atestación lo daba por volumen montado y bloqueaba toda ejecución).
    empty = tmp_path / "data"
    empty.mkdir()
    assert executor_module._holds_data(str(empty)) is False
    assert executor_module._holds_data(str(tmp_path / "no-existe")) is False
    (empty / "nexaro.db").write_bytes(b"x")
    assert executor_module._holds_data(str(empty)) is True
    link = tmp_path / "enlace"
    link.symlink_to(empty)
    assert executor_module._holds_data(str(link)) is True
    checks = executor_module.attest(
        _config(tmp_path, forbidden_paths=(str(tmp_path / "vacio"),))
    ).checks
    assert checks["no_data_volume"] is True


def test_mount_point_counts_as_data_even_if_empty(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty = tmp_path / "data"
    empty.mkdir()
    monkeypatch.setattr(executor_module.os.path, "ismount", lambda p: str(p) == str(empty))
    assert executor_module._holds_data(str(empty)) is True
