"""Ejecución acotada de procesos para el runtime de agentes (APEX M3).

Corrige el hallazgo R3 de la revisión de la PR #93: allí ``subprocess.run(capture_output=True)``
acumulaba en memoria toda la salida del proceso y el ``timeout`` solo mataba al hijo directo,
no a sus descendientes.

Garantías de :func:`run_bounded`:

- sin shell; ``argv`` explícito y entorno explícito (nada se hereda del backend);
- la salida se lee en streaming y nunca se guardan más de ``max_output_bytes`` por flujo;
  si se supera, se mata el proceso y el resultado queda marcado como truncado;
- plazo de reloj de pared: al vencer se mata con SIGKILL todo el grupo de procesos;
- límites del kernel en el hijo (``setrlimit``) aplicados antes de ``exec``: CPU, memoria
  virtual, tamaño de archivo escrito, descriptores abiertos y core dumps desactivados;
- al terminar se mata el grupo entero, para que ningún nieto siga vivo con los pipes.

Esto NO es un sandbox: el proceso ve el sistema de archivos y la red del backend, corre con
su mismo usuario y un descendiente que llame a ``setsid`` escapa del grupo. Por eso ningún
endpoint usa este módulo para herramientas mutadoras (ver docs/security/AGENT_EXECUTION.md).
Solo POSIX.
"""

from __future__ import annotations

import contextlib
import json
import os
import selectors
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

# Se ejecuta en el hijo con ``python -I -S``: aplica umask, Landlock y límites, y hace exec del
# comando real. Hacerlo así evita ``preexec_fn``, que no es seguro con hilos (el backend usa
# hilos). Si se pide Landlock y el kernel no lo aplica, el hijo NO ejecuta nada (exit 126).
_LAUNCHER = """\
import ctypes, json, os, resource, struct, sys
spec = json.loads(sys.argv[1])
argv = sys.argv[2:]

def fail(msg):
    sys.stderr.write("nexaro-exec: %s\\n" % msg)
    os._exit(126)

if spec.get("umask") is not None:
    os.umask(spec["umask"])
fs = spec.get("landlock")
if fs is not None:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    CREATE, ADD_RULE, RESTRICT = 444, 445, 446  # iguales en x86_64 y arm64
    abi = libc.syscall(CREATE, None, 0, 1)
    if abi < 1:
        fail("landlock no disponible")
    handled = (1 << 13) - 1
    if abi >= 2: handled |= 1 << 13
    if abi >= 3: handled |= 1 << 14
    if abi >= 5: handled |= 1 << 15
    ro = (1 << 0) | (1 << 2) | (1 << 3)  # EXECUTE, READ_FILE, READ_DIR
    if abi >= 6:
        # Además aísla señales y sockets abstractos del resto de procesos (incl. el ejecutor).
        attr = struct.pack("=QQQ", handled, 0, 0x1 | 0x2)
    else:
        attr = struct.pack("=Q", handled)
    buf = ctypes.create_string_buffer(attr, len(attr))
    ruleset = libc.syscall(CREATE, buf, len(attr), 0)
    if ruleset < 0:
        fail("landlock_create_ruleset: %s" % os.strerror(ctypes.get_errno()))
    for path, access in [(p, ro) for p in fs["ro"]] + [(p, handled) for p in fs["rw"]]:
        try:
            fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        if not os.path.isdir(path):
            access &= (1 << 0) | (1 << 1) | (1 << 2) | ((1 << 14) | (1 << 15))
        rule = ctypes.create_string_buffer(struct.pack("=Qi", access, fd), 12)
        if libc.syscall(ADD_RULE, ruleset, 1, rule, 0) < 0:
            fail("landlock_add_rule %s: %s" % (path, os.strerror(ctypes.get_errno())))
        os.close(fd)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        fail("no_new_privs")
    if libc.syscall(RESTRICT, ruleset, 0) < 0:
        fail("landlock_restrict_self: %s" % os.strerror(ctypes.get_errno()))
    os.close(ruleset)
for name, value in spec["rlimits"].items():
    resource.setrlimit(getattr(resource, name), (value, value))
try:
    os.execvp(argv[0], argv)
except OSError as exc:
    sys.stderr.write("nexaro-exec: %s: %s\\n" % (argv[0], exc.strerror))
    os._exit(127)
"""

# Rutas de solo lectura que un intérprete necesita dentro del contenedor ejecutor.
SYSTEM_READ_ONLY = ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc", "/dev/urandom", "/dev/zero")


def landlock_abi() -> int:
    """Versión de la ABI de Landlock que ofrece el kernel (0 si no hay)."""
    if not sys.platform.startswith("linux"):
        return 0
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return max(0, int(libc.syscall(444, None, 0, 1)))


@dataclass(frozen=True)
class FsPolicy:
    """Sistema de archivos visible para el hijo (Landlock). Todo lo demás queda denegado:
    otros workspaces, ``/proc``, ``/app``, el socket del ejecutor, etc."""

    read_write: tuple[str, ...]
    read_only: tuple[str, ...] = SYSTEM_READ_ONLY

    def spec(self) -> dict[str, list[str]]:
        return {"ro": list(self.read_only), "rw": [*self.read_write, "/dev/null"]}


_CHUNK = 64 * 1024
_REAP_GRACE_SECONDS = 0.5
SAFE_PATH = "/usr/local/bin:/usr/bin:/bin"


class ProcessSpawnError(RuntimeError):
    """El proceso no pudo arrancar (no por un fallo del comando)."""


@dataclass(frozen=True)
class ProcessLimits:
    timeout_seconds: float = 30.0
    max_output_bytes: int = 256 * 1024
    cpu_seconds: int = 30
    memory_bytes: int = 512 * 1024 * 1024
    max_file_bytes: int = 16 * 1024 * 1024
    max_open_files: int = 256
    # RLIMIT_NPROC cuenta todos los hilos del usuario real, incluidos los del backend.
    # Solo tiene sentido con un uid dedicado; por eso está desactivado por defecto.
    max_processes: int | None = None

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0 or self.max_output_bytes < 0:
            raise ValueError("Límites de proceso inválidos")
        for value in (self.cpu_seconds, self.memory_bytes, self.max_file_bytes):
            if value <= 0:
                raise ValueError("Límites de proceso inválidos")
        if self.max_open_files < 16:
            raise ValueError("max_open_files debe ser al menos 16")

    def rlimits(self) -> dict[str, int]:
        spec = {
            "RLIMIT_CPU": self.cpu_seconds,
            "RLIMIT_AS": self.memory_bytes,
            "RLIMIT_FSIZE": self.max_file_bytes,
            "RLIMIT_NOFILE": self.max_open_files,
            "RLIMIT_CORE": 0,
        }
        if self.max_processes is not None:
            spec["RLIMIT_NPROC"] = self.max_processes
        return spec


@dataclass(frozen=True)
class ProcessResult:
    exit_code: int | None
    signal: int | None
    stdout: bytes
    stderr: bytes
    truncated: bool
    timed_out: bool
    duration_seconds: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.truncated and not self.timed_out


def safe_env(home: str, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Entorno mínimo; nunca copia variables del backend (secretos, tokens, rutas)."""
    env = {
        "PATH": SAFE_PATH,
        "HOME": home,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "cat",
        "PAGER": "cat",
    }
    if extra:
        env.update(extra)
    return env


def _kill_group(pgid: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


def run_bounded(
    argv: Sequence[str],
    *,
    cwd: str,
    env: Mapping[str, str],
    limits: ProcessLimits | None = None,
    fs_policy: FsPolicy | None = None,
    umask: int | None = None,
) -> ProcessResult:
    """Ejecuta ``argv`` con salida, tiempo y recursos acotados. Ver docstring del módulo."""
    if os.name != "posix":
        raise ProcessSpawnError("La ejecución acotada solo está soportada en POSIX")
    if not argv or any(not isinstance(a, str) or "\x00" in a for a in argv):
        raise ValueError("argv inválido")
    limits = limits or ProcessLimits()
    spec = {
        "rlimits": limits.rlimits(),
        "umask": umask,
        "landlock": fs_policy.spec() if fs_policy else None,
    }
    command = [sys.executable, "-I", "-S", "-c", _LAUNCHER, json.dumps(spec), *argv]

    started = time.monotonic()
    deadline = started + limits.timeout_seconds
    try:
        proc = subprocess.Popen(  # noqa: S603 - argv explícito, sin shell
            command,
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            close_fds=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise ProcessSpawnError(f"No se pudo iniciar el proceso: {exc.strerror}") from exc

    pgid = proc.pid  # start_new_session: el hijo lidera su propio grupo
    assert proc.stdout is not None and proc.stderr is not None
    out_fd, err_fd = proc.stdout.fileno(), proc.stderr.fileno()
    buffers = {out_fd: bytearray(), err_fd: bytearray()}
    truncated = timed_out = False
    reap_deadline: float | None = None

    sel = selectors.DefaultSelector()
    for stream in (proc.stdout, proc.stderr):
        os.set_blocking(stream.fileno(), False)
        sel.register(stream.fileno(), selectors.EVENT_READ)
    try:
        while sel.get_map():
            now = time.monotonic()
            if now >= deadline:
                timed_out = True
                break
            if reap_deadline is None and proc.poll() is not None:
                # El hijo terminó; los nietos pueden mantener los pipes abiertos.
                reap_deadline = now + _REAP_GRACE_SECONDS
            if reap_deadline is not None and now >= reap_deadline:
                break
            limit = min(deadline, reap_deadline or deadline) - now
            for key, _ in sel.select(timeout=max(0.0, min(limit, 0.25))):
                fd = key.fd
                try:
                    chunk = os.read(fd, _CHUNK)
                except BlockingIOError:
                    continue
                if not chunk:
                    sel.unregister(fd)
                    continue
                buf = buffers[fd]
                room = limits.max_output_bytes - len(buf)
                if len(chunk) > room:
                    buf += chunk[: max(room, 0)]
                    truncated = True
                else:
                    buf += chunk
            if truncated:
                break
    finally:
        sel.close()
        _kill_group(pgid)
        proc.stdout.close()
        proc.stderr.close()
        returncode = proc.wait()

    duration = time.monotonic() - started
    killed_by_us = timed_out or truncated
    if returncode < 0:
        exit_code, sig = None, -returncode
    else:
        exit_code, sig = returncode, None
    if killed_by_us and sig == signal.SIGKILL:
        # Lo matamos nosotros; no es el código de salida del comando.
        exit_code = None
    return ProcessResult(
        exit_code=exit_code,
        signal=sig,
        stdout=bytes(buffers[out_fd]),
        stderr=bytes(buffers[err_fd]),
        truncated=truncated,
        timed_out=timed_out,
        duration_seconds=duration,
    )
