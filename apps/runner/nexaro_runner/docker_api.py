"""Un contenedor efímero por ejecución, con la API HTTP de Docker (sin CLI ni SDK).

La especificación del contenedor se construye SOLO aquí, con valores fijos: la petición aporta
archivos y un plazo, nunca opciones de Docker. Límites = los de scripts/quality_eval.py.
"""

import base64
import contextlib
import json
import secrets
import struct
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from nexaro_runner.config import RunnerSettings

LABEL = "nexaro.sandbox"
MAX_PAYLOAD_BYTES = 120_000  # una variable de entorno en Linux no admite más de 128 KiB
LINT_SECONDS = 15  # tope de Ruff dentro del sandbox (run.py)
OVERHEAD_SECONDS = 15  # arrancar, parar y leer logs
MAX_LOG_CHARS = 20_000


class SandboxError(Exception):
    """Docker no responde o rechazó el contenedor. El código NO se ha ejecutado."""


class PayloadTooLarge(ValueError):
    pass


@dataclass
class RunResult:
    executed: bool  # False: no llegó a ejecutarse (error de preparación)
    exit_code: int | None
    timed_out: bool = False
    oom_killed: bool = False
    duration_seconds: float = 0.0
    tests: int = 0
    passed: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    phase: str = ""
    output: str = ""
    error: str | None = None
    lint: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _client_args(docker_host: str, token: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"}
    if docker_host.startswith("unix://"):
        return {
            "transport": httpx.AsyncHTTPTransport(uds=docker_host.removeprefix("unix://")),
            "base_url": "http://docker",
            "headers": headers,
        }
    if docker_host.startswith("tcp://"):
        return {
            "base_url": "http://" + docker_host.removeprefix("tcp://"),
            "headers": headers,
        }
    raise ValueError(f"NEXARO_RUNNER_DOCKER_HOST no soportado: {docker_host!r}")

def demux(raw: bytes) -> str:
    """Logs de Docker sin TTY: tramas [stream 0-2, 0, 0, 0, tamaño (4 bytes BE)] + datos. Si algo
    no tiene esa forma, se devuelve el texto tal cual (nunca se trocea a ciegas)."""
    out = bytearray()
    position = 0
    while position < len(raw):
        header = raw[position : position + 8]
        if len(header) < 8 or header[0] > 2 or header[1:4] != b"\x00\x00\x00":
            return raw.decode("utf-8", errors="replace")
        size = struct.unpack(">I", header[4:8])[0]
        out += raw[position + 8 : position + 8 + size]
        position += 8 + size
    return out.decode("utf-8", errors="replace")


def encode_payload(files: list[dict[str, str]]) -> str:
    payload = base64.b64encode(json.dumps(files).encode("utf-8")).decode("ascii")
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise PayloadTooLarge("Los archivos superan el tamaño máximo del sandbox")
    return payload


class DockerSandbox:
    def __init__(self, settings: RunnerSettings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        args = _client_args(settings.docker_host, settings.broker_token or settings.token)
        if transport is not None:  # pruebas
            args["transport"] = transport
        self._args = args

    def container_spec(self, payload: str, nonce: str, timeout: int, lint: bool) -> dict[str, Any]:
        s = self._settings
        memory = s.memory_bytes
        return {
            "Image": s.image,
            "Cmd": ["python", "-I", "-B", "/opt/nexaro/run.py"],
            "Env": [
                f"NEXARO_SANDBOX_PAYLOAD={payload}",
                f"NEXARO_SANDBOX_NONCE={nonce}",
                f"NEXARO_SANDBOX_TIMEOUT={timeout}",
                f"NEXARO_SANDBOX_LINT={'1' if lint else '0'}",
                "HOME=/tmp",
                "PYTHONDONTWRITEBYTECODE=1",
            ],
            "User": "65534:65534",
            "WorkingDir": "/tmp",  # noqa: S108 - /tmp del contenedor (tmpfs propio)
            "NetworkDisabled": True,
            "AttachStdin": False,
            "OpenStdin": False,
            "Tty": False,
            "Labels": {LABEL: "1"},
            "HostConfig": {
                "NetworkMode": "none",
                "ReadonlyRootfs": True,
                "Privileged": False,
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges"],
                "Memory": memory,
                "MemorySwap": memory,  # sin swap: el límite es real
                "NanoCpus": int(s.cpu_limit * 1_000_000_000),
                "PidsLimit": s.pids_limit,
                "IpcMode": "none",
                "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=64m,mode=1777"},  # noqa: S108  # nosec B108: isolated ephemeral tmpfs inside the sandbox
                "Binds": [],
                "Mounts": [],
                "Devices": [],
                "Ulimits": [
                    {"Name": "nofile", "Soft": 256, "Hard": 256},
                    {"Name": "fsize", "Soft": 16 * 1024**2, "Hard": 16 * 1024**2},
                    {"Name": "core", "Soft": 0, "Hard": 0},
                ],
                "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m"}},
                "AutoRemove": False,  # se borra a mano tras leer los logs
                "RestartPolicy": {"Name": "no"},
            },
        }

    async def cleanup_stale(self) -> int:
        """Borra contenedores del sandbox que quedaran de un runner que se cayó."""
        filters = json.dumps({"label": [f"{LABEL}=1"]})
        async with httpx.AsyncClient(timeout=10, **self._args) as docker:
            response = await docker.get("/containers/json", params={"all": "1", "filters": filters})
            response.raise_for_status()
            stale = [c["Id"] for c in response.json()]
            for container_id in stale:
                await docker.delete(f"/containers/{container_id}", params={"force": "1", "v": "1"})
        return len(stale)

    async def run(self, files: list[dict[str, str]], timeout: int, lint: bool) -> RunResult:
        timeout = min(timeout, self._settings.max_timeout_seconds)
        payload = encode_payload(files)
        nonce = secrets.token_hex(16)
        name = f"nexaro-sbx-{uuid.uuid4().hex[:12]}"
        wait_seconds = timeout + (LINT_SECONDS if lint else 0) + OVERHEAD_SECONDS
        started = time.monotonic()
        container_id: str | None = None
        async with httpx.AsyncClient(timeout=30, **self._args) as docker:
            try:
                created = await docker.post(
                    "/containers/create",
                    params={"name": name},
                    json=self.container_spec(payload, nonce, timeout, lint),
                )
                if created.status_code == 404:
                    raise SandboxError(f"Falta la imagen {self._settings.image}: constrúyela")
                created.raise_for_status()
                container_id = str(created.json()["Id"])
                (await docker.post(f"/containers/{container_id}/start")).raise_for_status()
                timed_out = False
                try:
                    waited = await docker.post(
                        f"/containers/{container_id}/wait", timeout=wait_seconds
                    )
                    waited.raise_for_status()
                    exit_code: int | None = int(waited.json().get("StatusCode", -1))
                except httpx.TimeoutException:
                    timed_out = True
                    exit_code = None
                    await docker.post(f"/containers/{container_id}/kill")
                state = (await docker.get(f"/containers/{container_id}/json")).json()
                logs = await docker.get(
                    f"/containers/{container_id}/logs", params={"stdout": "1", "stderr": "1"}
                )
                text = demux(logs.content)
            except httpx.HTTPError as exc:
                raise SandboxError(f"Docker no responde: {type(exc).__name__}") from exc
            finally:
                if container_id is not None:
                    # Si falla, cleanup_stale lo recogerá en el próximo arranque.
                    with contextlib.suppress(httpx.HTTPError):
                        await docker.delete(
                            f"/containers/{container_id}", params={"force": "1", "v": "1"}
                        )
        return self._result(text, nonce, exit_code, timed_out, state, started)

    @staticmethod
    def _result(
        text: str,
        nonce: str,
        exit_code: int | None,
        timed_out: bool,
        state: dict[str, Any],
        started: float,
    ) -> RunResult:
        oom = bool((state.get("State") or {}).get("OOMKilled"))
        report: dict[str, Any] = {}
        for line in reversed(text.splitlines()):
            if line.startswith(nonce):
                try:
                    report = json.loads(line[len(nonce) :])
                except ValueError:
                    report = {}
                break
        visible = "\n".join(ln for ln in text.splitlines() if not ln.startswith(nonce))
        duration = round(time.monotonic() - started, 3)
        if not report:
            # Ni resultado: matado por memoria, tiempo o procesos antes de terminar.
            return RunResult(
                executed=True, exit_code=exit_code, timed_out=timed_out, oom_killed=oom,
                duration_seconds=duration, output=visible[-MAX_LOG_CHARS:],
                error="El sandbox terminó sin resultado",
            )  # fmt: skip
        if "error" in report and "exit_code" not in report:
            return RunResult(executed=False, exit_code=None, error=str(report["error"])[:300])
        inner_code = report.get("exit_code")
        return RunResult(
            executed=True,
            exit_code=inner_code if isinstance(inner_code, int) else None,
            timed_out=timed_out or bool(report.get("timed_out")),
            oom_killed=oom,
            duration_seconds=float(report.get("duration") or duration),
            tests=int(report.get("tests", 0)),
            passed=int(report.get("passed", 0)),
            failures=int(report.get("failures", 0)),
            errors=int(report.get("errors", 0)),
            skipped=int(report.get("skipped", 0)),
            phase=str(report.get("phase", "")),
            output=(str(report.get("output", "")) + visible)[-MAX_LOG_CHARS:],
            lint=list(report.get("lint") or [])[:200],
        )
