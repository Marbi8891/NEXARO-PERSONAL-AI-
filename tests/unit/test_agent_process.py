"""Ejecución acotada (APEX M3, hallazgo R3): salida, tiempo, recursos y entorno."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from products.agent_runtime.process import (
    FsPolicy,
    ProcessLimits,
    ProcessSpawnError,
    landlock_abi,
    run_bounded,
    safe_env,
)

pytestmark = pytest.mark.skipif(os.name != "posix", reason="solo POSIX")

PY = sys.executable


def _run(tmp_path: Path, argv: list[str], **limits: object):
    return run_bounded(
        argv, cwd=str(tmp_path), env=safe_env(str(tmp_path)), limits=ProcessLimits(**limits)
    )


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Un zombi aún "existe": comprueba el estado si /proc está disponible.
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        return "zombie" not in status.read_text()
    return True


def _wait_dead(pid: int, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not _alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_success_captures_stdout_and_stderr(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "import sys; print('out'); print('err', file=sys.stderr)"])
    assert result.ok
    assert result.exit_code == 0 and result.signal is None
    assert result.stdout == b"out\n" and result.stderr == b"err\n"


def test_nonzero_exit_code_is_reported(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "raise SystemExit(3)"])
    assert result.exit_code == 3 and not result.ok


def test_missing_command_exits_127(tmp_path: Path) -> None:
    result = _run(tmp_path, ["nexaro-no-existe"])
    assert result.exit_code == 127
    assert b"nexaro-no-existe" in result.stderr


def test_no_shell_interpretation(tmp_path: Path) -> None:
    result = _run(tmp_path, ["echo", "$HOME; rm -rf /"])
    assert result.stdout == b"$HOME; rm -rf /\n"


def test_output_is_capped_and_process_killed(tmp_path: Path) -> None:
    # Un productor infinito: sin límite agotaría la memoria del backend.
    start = time.monotonic()
    result = _run(tmp_path, ["yes"], max_output_bytes=4096, timeout_seconds=10)
    assert result.truncated and not result.ok
    assert len(result.stdout) == 4096
    assert result.exit_code is None
    assert time.monotonic() - start < 5


def test_stderr_is_capped_independently(tmp_path: Path) -> None:
    code = "import sys\nwhile True: sys.stderr.write('x' * 1000)"
    result = _run(tmp_path, [PY, "-c", code], max_output_bytes=2000, timeout_seconds=10)
    assert result.truncated and len(result.stderr) == 2000


def test_timeout_kills_process_and_grandchildren(tmp_path: Path) -> None:
    pidfile = tmp_path / "grandchild.pid"
    code = (
        "import subprocess, sys, time\n"
        f"p = subprocess.Popen([{PY!r}, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    start = time.monotonic()
    result = _run(tmp_path, [PY, "-c", code], timeout_seconds=1.5)
    assert result.timed_out and result.exit_code is None and not result.ok
    assert time.monotonic() - start < 5
    assert _wait_dead(int(pidfile.read_text())), "el nieto sigue vivo tras el timeout"


def test_background_grandchild_holding_pipes_does_not_hang(tmp_path: Path) -> None:
    # El hijo sale enseguida, pero deja un nieto con stdout abierto.
    pidfile = tmp_path / "bg.pid"
    code = (
        "import subprocess\n"
        f"p = subprocess.Popen([{PY!r}, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
        "print('done')\n"
    )
    start = time.monotonic()
    result = _run(tmp_path, [PY, "-c", code], timeout_seconds=20)
    assert result.exit_code == 0 and result.stdout == b"done\n"
    assert time.monotonic() - start < 5
    assert _wait_dead(int(pidfile.read_text()))


def test_cpu_limit(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "while True: pass"], cpu_seconds=1, timeout_seconds=15)
    assert not result.timed_out
    assert result.signal is not None  # SIGXCPU o SIGKILL del kernel
    assert not result.ok


def test_memory_limit(tmp_path: Path) -> None:
    code = "b = bytearray(512 * 1024 * 1024)\nprint('allocated')"
    result = _run(tmp_path, [PY, "-c", code], memory_bytes=256 * 1024 * 1024)
    assert not result.ok
    assert b"allocated" not in result.stdout
    assert b"MemoryError" in result.stderr


def test_file_size_limit(tmp_path: Path) -> None:
    code = "open('big', 'wb').write(b'x' * 200_000)"
    result = _run(tmp_path, [PY, "-c", code], max_file_bytes=100_000)
    assert not result.ok
    assert (tmp_path / "big").stat().st_size <= 100_000


def test_core_dumps_disabled_and_nofile_applied(tmp_path: Path) -> None:
    code = (
        "import resource\n"
        "print(resource.getrlimit(resource.RLIMIT_CORE)[1],"
        " resource.getrlimit(resource.RLIMIT_NOFILE)[1])"
    )
    result = _run(tmp_path, [PY, "-c", code], max_open_files=64)
    assert result.stdout.split() == [b"0", b"64"]


def test_environment_is_not_inherited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXARO_TEST_SECRET", "s3cr3t")
    result = _run(tmp_path, ["env"])
    assert b"s3cr3t" not in result.stdout
    assert b"NEXARO_TEST_SECRET" not in result.stdout
    assert f"HOME={tmp_path}".encode() in result.stdout


def test_stdin_is_closed(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "import sys; print(repr(sys.stdin.read()))"])
    assert result.stdout == b"''\n"


def test_runs_in_new_session(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "import os; print(os.getsid(0) == os.getpid())"])
    assert result.stdout == b"True\n"


def test_cwd_is_respected(tmp_path: Path) -> None:
    result = _run(tmp_path, [PY, "-c", "import os; print(os.getcwd())"])
    assert result.stdout.decode().strip() == str(tmp_path.resolve())


@pytest.mark.parametrize("argv", [[], ["a\x00b"], [123]])
def test_invalid_argv_rejected(tmp_path: Path, argv: list) -> None:
    with pytest.raises(ValueError):
        _run(tmp_path, argv)


def test_missing_cwd_raises_spawn_error(tmp_path: Path) -> None:
    with pytest.raises(ProcessSpawnError):
        run_bounded(["true"], cwd=str(tmp_path / "nope"), env=safe_env(str(tmp_path)))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout_seconds": 0},
        {"max_output_bytes": -1},
        {"cpu_seconds": 0},
        {"memory_bytes": 0},
        {"max_open_files": 3},
    ],
)
def test_invalid_limits_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        ProcessLimits(**kwargs)


def test_no_api_module_uses_process_runner() -> None:
    # El backend nunca crea procesos: solo el servicio ejecutor (otro contenedor) usa este
    # módulo (docs/security/AGENT_EXECUTOR.md).
    root = Path(__file__).resolve().parents[2]
    offenders = [
        str(p.relative_to(root))
        for base in ("apps", "products", "packages")
        for p in (root / base).rglob("*.py")
        if "agent_runtime.process" in p.read_text(encoding="utf-8")
        and p.relative_to(root).as_posix()
        not in {"products/agent_runtime/process.py", "products/agent_runtime/executor.py"}
    ]
    assert offenders == []


from tests.agent_sandbox import READ_ONLY, SEARCH_PATH  # noqa: E402

needs_landlock = pytest.mark.skipif(landlock_abi() < 1, reason="el kernel no ofrece Landlock")


@needs_landlock
def test_landlock_confines_the_job_to_its_directory(tmp_path: Path) -> None:
    mine, sibling = tmp_path / "mine", tmp_path / "sibling"
    mine.mkdir()
    sibling.mkdir()
    (sibling / "secret").write_text("x")
    code = (
        "import os\n"
        "open('w.txt', 'w').write('ok')\n"
        "for t in ['../sibling/secret', '/proc/self/environ']:\n"
        "    try: open(t).read(); print('LEAK')\n"
        "    except OSError: print('denied')\n"
        "try: os.listdir('..'); print('LEAK')\n"
        "except OSError: print('denied')\n"
    )
    result = run_bounded(
        ["python3", "-c", code],
        cwd=str(mine),
        env=safe_env(str(mine), {"PATH": SEARCH_PATH}),
        fs_policy=FsPolicy(read_write=(str(mine),), read_only=READ_ONLY),
        umask=0o007,
    )
    assert result.exit_code == 0, result.stderr
    assert result.stdout == b"denied\ndenied\ndenied\n"
    assert (mine / "w.txt").stat().st_mode & 0o777 == 0o660


@needs_landlock
def test_landlock_job_cannot_signal_its_parent(tmp_path: Path) -> None:
    if landlock_abi() < 6:
        pytest.skip("aislamiento de señales requiere Landlock ABI 6")
    code = (
        "import os\ntry: os.kill(os.getppid(), 0); print('LEAK')\nexcept OSError: print('denied')"
    )
    result = run_bounded(
        ["python3", "-c", code],
        cwd=str(tmp_path),
        env=safe_env(str(tmp_path), {"PATH": SEARCH_PATH}),
        fs_policy=FsPolicy(read_write=(str(tmp_path),), read_only=READ_ONLY),
    )
    assert result.stdout == b"denied\n"
