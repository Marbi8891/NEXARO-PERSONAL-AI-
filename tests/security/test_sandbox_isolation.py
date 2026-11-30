"""Sandbox de código con Docker REAL (ADR-0041): aislamiento y límites de recursos.

Cadena completa: cliente del backend → API del runner → Docker → contenedor efímero. Se omite
sin Docker o sin la imagen. Imagen: NEXARO_TEST_SANDBOX_IMAGE (por defecto la de producción,
nexaro-sandbox-python:1; constrúyela con `docker build -t nexaro-sandbox-python:1
infrastructure/sandbox`). Socket: NEXARO_TEST_DOCKER_SOCKET (por defecto /var/run/docker.sock).
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from code_validation import SourceFile, ValidationStatus
from code_validation.sandbox import SandboxClient, validate_and_execute
from nexaro_runner.config import RunnerSettings
from nexaro_runner.docker_api import DockerSandbox
from nexaro_runner.main import create_app

pytestmark = pytest.mark.security

IMAGE = os.environ.get("NEXARO_TEST_SANDBOX_IMAGE", "nexaro-sandbox-python:1")
SOCKET = os.environ.get("NEXARO_TEST_DOCKER_SOCKET", "/var/run/docker.sock")
# Por dónde habla el runner con Docker: el socket (por defecto) o un docker-socket-proxy
# (p. ej. tcp://127.0.0.1:2375) para probar la cadena de compose.sandbox.yaml.
RUNNER_DOCKER_HOST = os.environ.get("NEXARO_TEST_RUNNER_DOCKER_HOST", f"unix://{SOCKET}")
TOKEN = "s" * 40


def _docker_problem() -> str | None:
    if not Path(SOCKET).exists():
        return f"sin Docker ({SOCKET} no existe)"
    transport = httpx.HTTPTransport(uds=SOCKET)
    try:
        with httpx.Client(transport=transport, base_url="http://docker", timeout=5) as docker:
            if docker.get(f"/images/{IMAGE}/json").status_code != 200:
                return f"falta la imagen {IMAGE}"
    except httpx.HTTPError as exc:
        return f"Docker no responde ({type(exc).__name__})"
    return None


PROBLEM = _docker_problem()
pytestmark = [pytest.mark.security, pytest.mark.skipif(PROBLEM is not None, reason=PROBLEM or "")]


def settings(**overrides: Any) -> RunnerSettings:
    values = {"NEXARO_RUNNER_TOKEN": TOKEN, "NEXARO_RUNNER_DOCKER_HOST": RUNNER_DOCKER_HOST,
              "NEXARO_CODE_SANDBOX_IMAGE": IMAGE, **overrides}  # fmt: skip
    return RunnerSettings(**values)


def sandbox_run(files: dict[str, str], timeout: int = 10, **overrides: Any) -> dict[str, Any]:
    sandbox = DockerSandbox(settings(**overrides))
    payload = [{"path": p, "content": c} for p, c in files.items()]
    return asyncio.run(sandbox.run(payload, timeout, lint=False)).to_dict()


def containers_left() -> list[str]:
    with httpx.Client(transport=httpx.HTTPTransport(uds=SOCKET), base_url="http://docker") as d:
        filters = json.dumps({"label": ["nexaro.sandbox=1"]})
        return [
            c["Id"]
            for c in d.get("/containers/json", params={"all": "1", "filters": filters}).json()
        ]


@pytest.fixture(autouse=True)
def no_leftovers() -> Any:
    yield
    assert containers_left() == [], "el sandbox dejó contenedores sin borrar"


PROBES = r"""
import os, pathlib, socket

import pytest


def test_no_network():
    with pytest.raises(OSError):
        socket.create_connection(("1.1.1.1", 53), timeout=2)


def test_only_loopback_interface():
    # Determinista: no depende de que la máquina tenga o no salida a Internet.
    lines = pathlib.Path("/proc/net/dev").read_text().splitlines()[2:]
    assert [line.split(":")[0].strip() for line in lines] == ["lo"]


def test_no_dns():
    with pytest.raises(OSError):
        socket.getaddrinfo("example.com", 80)


def test_no_docker_socket():
    assert not os.path.exists("/var/run/docker.sock")


@pytest.mark.parametrize("path", ["/etc/x", "/opt/nexaro/run.py", "/usr/local/x", "/x"])
def test_root_filesystem_is_read_only(path):
    with pytest.raises(OSError):
        open(path, "w")


def test_unprivileged_user():
    assert os.getuid() == 65534 and os.geteuid() == 65534


def test_no_secrets_or_payload_in_the_environment():
    assert not [k for k in os.environ if any(w in k for w in ("TOKEN", "SECRET", "KEY", "NEXARO"))]


def test_no_host_mounts():
    mounts = pathlib.Path("/proc/mounts").read_text()
    for forbidden in ("docker.sock", " /data ", " /app ", " /knowledge "):
        assert forbidden not in mounts


def test_tmp_is_noexec():
    script = pathlib.Path("/tmp/x.sh")
    script.write_text("#!/bin/sh\necho hola\n")
    script.chmod(0o755)
    with pytest.raises(PermissionError):
        os.execv(str(script), [str(script)])
"""


# §16.16 y §16.17 — sin red y sin acceso a recursos prohibidos
def test_isolation_probes_pass_inside_the_container() -> None:
    result = sandbox_run({"test_probes.py": PROBES}, timeout=30)
    assert result["failures"] == 0 and result["errors"] == 0, result["output"]
    assert result["passed"] == 12


# §16.9 — timeout
def test_infinite_loop_is_killed_at_the_timeout() -> None:
    result = sandbox_run(
        {"test_loop.py": "def test_x():\n    while True:\n        pass\n"}, timeout=3
    )
    assert result["timed_out"] is True
    assert result["duration_seconds"] < 3 + 10


def test_memory_limit_kills_the_process() -> None:
    hog = (
        "def test_x():\n    data = []\n    while True:\n"
        "        data.append(bytearray(64 * 1024 * 1024))\n"
    )
    result = sandbox_run({"test_mem.py": hog}, NEXARO_CODE_SANDBOX_MEMORY_LIMIT="128m")
    assert result["oom_killed"] is True or result["failures"] + result["errors"] > 0
    assert result["passed"] == 0


def test_fork_bomb_is_limited() -> None:
    bomb = (
        "import os, time\n\n\ndef test_x():\n    count = 0\n    try:\n        while True:\n"
        "            if os.fork() == 0:\n"
        "                time.sleep(60)\n                os._exit(0)\n"
        "            count += 1\n    except OSError:\n        pass\n    assert count < 64\n"
    )
    result = sandbox_run({"test_fork.py": bomb}, timeout=5)
    assert result["passed"] == 1 or result["timed_out"] is True


def test_disk_writes_are_limited() -> None:
    fill = (
        "def test_x():\n    with open('/tmp/big', 'wb') as f:\n        for _ in range(100):\n"
        "            f.write(b'0' * 1024 * 1024)\n"
    )
    result = sandbox_run({"test_disk.py": fill})
    assert result["failures"] == 1


# §16.8 y §16.10 — código que falla al ejecutarse y ejecución exitosa, por la cadena completa
def _validate(answer: str, request: str) -> Any:
    app = create_app(settings())
    client = SandboxClient(
        "http://runner", TOKEN, timeout_seconds=20, transport=httpx.ASGITransport(app=app)
    )
    return asyncio.run(validate_and_execute(answer, request, client))


GOOD = """**calc.py**
```python
def dividir(a: float, b: float) -> float:
    if b == 0:
        raise ValueError("división por cero")
    return a / b
```

**test_calc.py**
```python
import pytest

from calc import dividir


@pytest.mark.parametrize(("a", "b", "c"), [(6, 3, 2), (1, 4, 0.25), (-8, 2, -4)])
def test_dividir(a, b, c):
    assert dividir(a, b) == c


def test_cero():
    with pytest.raises(ValueError):
        dividir(1, 0)
```
"""


def test_end_to_end_success_is_verified() -> None:
    report = _validate(GOOD, "Función dividir con tests pytest")
    assert report.status == ValidationStatus.VERIFIED, [i.message for i in report.issues]
    assert report.execution is not None and report.execution.tests_passed == 4


def test_end_to_end_runtime_failure_is_failed() -> None:
    broken = GOOD.replace("return a / b", "return a // b")
    report = _validate(broken, "Función dividir con tests pytest")
    assert report.status == ValidationStatus.FAILED
    assert "test_failure" in {i.type for i in report.errors}


def test_client_files_reach_the_container_unchanged() -> None:
    content = "# ñandú €\nTEXTO = 'áéíóú'\n"
    test = "from datos import TEXTO\n\n\ndef test_x():\n    assert TEXTO == 'áéíóú'\n"
    app = create_app(settings())
    client = SandboxClient("http://runner", TOKEN, transport=httpx.ASGITransport(app=app))
    outcome = asyncio.run(
        client.execute(
            [SourceFile("datos.py", content, "python"), SourceFile("test_datos.py", test, "python")]
        )
    )
    assert outcome.execution is not None and outcome.execution.tests_passed == 1


# §16.11 de punta a punta: un fallo que solo se ve ejecutando, corregido y verificado en Docker
def test_self_correction_loop_fixes_a_runtime_failure() -> None:
    from code_validation.loop import Generation, correct

    broken = GOOD.replace("return a / b", "return a // b")  # 1 / 4 → 0 en vez de 0.25
    fix = GOOD.split("**test_calc.py**")[0]  # solo calc.py, ya corregido

    async def model(messages: Any, keep: str | None) -> Generation:
        assert "test_dividir" in messages[1].content  # la salida real de pytest llega al modelo
        return Generation(fix, keep or "x")

    app = create_app(settings())
    client = SandboxClient("http://runner", TOKEN, transport=httpx.ASGITransport(app=app))
    result = asyncio.run(
        correct("Función dividir con tests pytest", broken, "coder", model, client=client)
    )
    assert [a.status for a in result.attempts] == [
        ValidationStatus.FAILED,
        ValidationStatus.VERIFIED,
    ]
    assert result.stop_reason == "verified" and result.corrected
