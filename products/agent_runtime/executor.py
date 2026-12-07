"""Servicio ejecutor de NEXARO (APEX M3, opción B). Se arranca con
``python -m products.agent_runtime.executor`` en el contenedor ``executor`` (perfil ``agents``).

Capas de aislamiento:

- **Contenedor** (compose): sin red, uid 10002, raíz de solo lectura, ``cap_drop: ALL``,
  ``no-new-privileges``, límites de pids y memoria propios. Solo monta los workspaces y el socket;
  nunca ``/data``.
- **Por ejecución** (:mod:`products.agent_runtime.process`):
  - Landlock: el proceso solo puede escribir en su workspace y leer el sistema;
  - aislamiento de señales;
  - rlimits;
  - plazo con kill del grupo;
  - salida acotada;
  - entorno limpio.
- **Petición**: solo acepta conexiones del uid del backend (``SO_PEERCRED``); el workspace va
  como clave sha256, nunca como ruta; los programas están en una lista cerrada.

Al arrancar se comprueba el sandbox (:func:`attest`). Si algo falla, el servicio responde a
``status`` con el motivo y rechaza toda ejecución: no hay modo degradado.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import socket
import stat
import struct
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from products.agent_runtime.executor_client import (
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    PROTOCOL_VERSION,
    ExecutorError,
    recv_message,
    send_message,
)
from products.agent_runtime.process import (
    SAFE_PATH,
    SYSTEM_READ_ONLY,
    FsPolicy,
    ProcessLimits,
    ProcessResult,
    ProcessSpawnError,
    run_bounded,
    safe_env,
)

log = logging.getLogger("nexaro.executor")

_WORKSPACE_KEY = re.compile(r"^[0-9a-f]{64}$")
_PEERCRED = struct.Struct("3i")
MAX_ARGS = 64
MAX_ARG_CHARS = 4096


@dataclass(frozen=True)
class ExecutorConfig:
    workspace_root: Path
    socket_path: Path
    peer_uid: int
    allowed_programs: frozenset[str] = frozenset({"python3"})
    forbidden_paths: tuple[str, ...] = ("/data",)
    max_timeout_seconds: float = 120.0
    max_output_bytes: int = 256 * 1024
    memory_bytes: int = 512 * 1024 * 1024
    max_processes: int = 64
    # En el contenedor el intérprete está en /usr/local (dentro de SYSTEM_READ_ONLY). Fuera de
    # él (tests, CI) puede vivir en otro prefijo: hay que declararlo aquí de forma explícita.
    search_path: str = SAFE_PATH
    extra_read_only: tuple[str, ...] = ()

    def env(self, home: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        return safe_env(home, {"PATH": self.search_path, **(extra or {})})

    def fs_policy(self, read_write: str) -> FsPolicy:
        return FsPolicy(read_write=(read_write,), read_only=SYSTEM_READ_ONLY + self.extra_read_only)

    @classmethod
    def from_env(cls) -> ExecutorConfig:
        env = os.environ
        return cls(
            workspace_root=Path(env.get("EXECUTOR_WORKSPACE_ROOT", "/workspaces")),
            socket_path=Path(env.get("EXECUTOR_SOCKET", "/run/nexaro-executor/executor.sock")),
            peer_uid=int(env.get("EXECUTOR_PEER_UID", "10001")),
        )


@dataclass(frozen=True)
class Attestation:
    checks: dict[str, bool] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(self.checks.values())

    def view(self) -> dict[str, Any]:
        return {"verified": self.ok, "checks": dict(self.checks)}


# --- comprobación del sandbox ----------------------------------------------------------------

_PROBE = """\
import os, sys
leaks = []
for target in sys.argv[1:]:
    try:
        if os.path.isdir(target):
            os.listdir(target)
        else:
            open(target, 'rb').read(1)
        leaks.append(target)
    except OSError:
        pass
try:
    os.kill(os.getppid(), 0)
    leaks.append('signal-parent')
except OSError:
    pass
print(leaks)
sys.exit(1 if leaks else 0)
"""


def _landlock_enforced(config: ExecutorConfig) -> bool:
    """Ejecuta una sonda con la misma política que un trabajo real. El ejecutor sí puede leer
    los objetivos (un archivo hermano y su propio ``/proc/<pid>/environ``); la sonda debe fallar
    en todos y no poder señalizar al padre. Comprobar solo la raíz de workspaces no probaría
    nada: sus permisos (0710) ya impiden listarla sin Landlock."""
    with (
        tempfile.TemporaryDirectory(prefix="nexaro-probe-") as probe,
        tempfile.TemporaryDirectory(prefix="nexaro-canary-") as canary,
    ):
        secret = Path(canary) / "canary"
        secret.write_text("canary")
        targets = [str(secret), canary, f"/proc/{os.getpid()}/environ"]
        try:
            result = run_bounded(
                ["python3", "-c", _PROBE, *targets],
                cwd=probe,
                env=config.env(probe),
                limits=ProcessLimits(timeout_seconds=10, cpu_seconds=5),
                fs_policy=config.fs_policy(probe),
            )
        except ProcessSpawnError:
            return False
    if result.exit_code != 0:
        log.error("sonda de Landlock: exit=%s %s", result.exit_code, result.stderr[-300:])
    return result.exit_code == 0


def _holds_data(path: str) -> bool:
    """True si ``path`` puede exponer datos: es un punto de montaje (volumen o bind) o tiene
    contenido. La imagen crea ``/data`` vacío para el backend; eso no expone nada."""
    if not os.path.lexists(path):
        return False
    if os.path.islink(path) or not os.path.isdir(path) or os.path.ismount(path):
        return True
    try:
        return any(os.scandir(path))
    except OSError:
        return True  # sin poder mirar dentro, no se puede afirmar que esté vacío


def attest(config: ExecutorConfig) -> Attestation:
    try:
        interfaces = set(os.listdir("/sys/class/net"))
    except OSError:
        interfaces = {"unknown"}
    uid = os.getuid()
    checks = {
        "not_root": uid != 0,
        "uid_differs_from_backend": uid != config.peer_uid,
        "no_network": interfaces <= {"lo"},
        "no_data_volume": not any(_holds_data(p) for p in config.forbidden_paths),
        "workspace_root_is_dir": config.workspace_root.is_dir()
        and not config.workspace_root.is_symlink(),
        "landlock_enforced": _landlock_enforced(config),
    }
    return Attestation(checks)


# --- servicio --------------------------------------------------------------------------------


class Rejected(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _encode(result: ProcessResult) -> dict[str, Any]:
    return {
        "exit_code": result.exit_code,
        "signal": result.signal,
        "stdout": base64.b64encode(result.stdout).decode(),
        "stderr": base64.b64encode(result.stderr).decode(),
        "truncated": result.truncated,
        "timed_out": result.timed_out,
        "duration_seconds": round(result.duration_seconds, 3),
    }


class Executor:
    def __init__(self, config: ExecutorConfig, attestation: Attestation) -> None:
        self.config = config
        self.attestation = attestation

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        if request.get("v") != PROTOCOL_VERSION:
            raise Rejected("bad_version")
        op = request.get("op")
        if op == "status":
            return {"status": self.attestation.view()}
        if op != "run":
            raise Rejected("bad_op")
        if not self.attestation.ok:
            raise Rejected("sandbox_not_verified")
        workspace = self._workspace(request.get("workspace"))
        argv = self._argv(request.get("argv"))
        limits = self._limits(request.get("limits"))
        try:
            result = run_bounded(
                argv,
                cwd=str(workspace),
                env=self.config.env(str(workspace), {"TMPDIR": str(workspace)}),
                limits=limits,
                fs_policy=self.config.fs_policy(str(workspace)),
                umask=0o007,  # el backend (mismo grupo) debe poder leer lo que se genere
            )
        except ProcessSpawnError:
            raise Rejected("spawn_failed") from None
        return {"result": _encode(result)}

    def _workspace(self, key: object) -> Path:
        if not isinstance(key, str) or not _WORKSPACE_KEY.fullmatch(key):
            raise Rejected("bad_workspace")
        path = self.config.workspace_root / key
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            raise Rejected("workspace_not_found") from None
        if not stat.S_ISDIR(info.st_mode):
            raise Rejected("workspace_not_found")
        return path

    def _argv(self, argv: object) -> list[str]:
        if (
            not isinstance(argv, list)
            or not 1 <= len(argv) <= MAX_ARGS
            or not all(isinstance(a, str) and 0 < len(a) <= MAX_ARG_CHARS for a in argv)
            or any("\x00" in a for a in argv)
        ):
            raise Rejected("bad_argv")
        if argv[0] not in self.config.allowed_programs:
            raise Rejected("program_not_allowed")
        return list(argv)

    def _limits(self, raw: object) -> ProcessLimits:
        raw = raw if isinstance(raw, dict) else {}
        try:
            timeout = float(raw.get("timeout_seconds", 30))
            output = int(raw.get("max_output_bytes", 64 * 1024))
        except (TypeError, ValueError):
            raise Rejected("bad_limits") from None
        if not 0 < timeout <= self.config.max_timeout_seconds:
            raise Rejected("bad_limits")
        if not 0 <= output <= self.config.max_output_bytes:
            raise Rejected("bad_limits")
        return ProcessLimits(
            timeout_seconds=timeout,
            max_output_bytes=output,
            cpu_seconds=max(1, int(timeout)),
            memory_bytes=self.config.memory_bytes,
            max_processes=self.config.max_processes,
        )

    # --- socket ------------------------------------------------------------------------------

    def serve_connection(self, conn: socket.socket) -> None:
        conn.settimeout(5.0)
        try:
            creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEERCRED.size)
            _pid, uid, _gid = _PEERCRED.unpack(creds)
            if uid != self.config.peer_uid:
                log.warning("conexión rechazada: uid %s", uid)
                send_message(conn, {"ok": False, "error": "forbidden"}, MAX_RESPONSE_BYTES)
                return
            request = recv_message(conn, MAX_REQUEST_BYTES)
            conn.settimeout(None)
            try:
                response = {"ok": True, **self.handle(request)}
            except Rejected as exc:
                response = {"ok": False, "error": exc.code}
            log.info(
                "petición op=%s ok=%s error=%s",
                request.get("op"),
                response["ok"],
                response.get("error"),
            )
            conn.settimeout(10.0)
            send_message(conn, response, MAX_RESPONSE_BYTES)
        except (ExecutorError, OSError, ValueError) as exc:
            log.warning("conexión fallida: %s", type(exc).__name__)

    def serve_forever(self, server: socket.socket) -> None:
        # De una en una: memoria y CPU predecibles en el T480; el backend espera en la cola.
        while True:
            conn, _ = server.accept()
            with conn:
                self.serve_connection(conn)


def bind(socket_path: Path) -> socket.socket:
    if socket_path.is_socket() or socket_path.is_symlink():
        socket_path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o117)  # socket 0660: solo el grupo compartido con el backend
    try:
        server.bind(str(socket_path))
    finally:
        os.umask(old)
    server.listen(8)
    return server


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = ExecutorConfig.from_env()
    attestation = attest(config)
    log.info("atestación del sandbox: %s", json.dumps(attestation.view(), sort_keys=True))
    if not attestation.ok:
        log.error("sandbox NO verificado: se rechazará toda ejecución")
    executor = Executor(config, attestation)
    with bind(config.socket_path) as server:
        executor.serve_forever(server)
    return 0


if __name__ == "__main__":
    sys.exit(main())
