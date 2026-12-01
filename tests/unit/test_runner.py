"""nexaro-runner (ADR-0041) con una API de Docker falsa: qué contenedor pide, que lo borra siempre
y que la petición no puede cambiar las opciones de aislamiento. La ejecución real contra Docker
está en tests/security/test_sandbox_isolation.py."""

import json
import struct
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from nexaro_runner.config import RunnerSettings, parse_memory
from nexaro_runner.docker_api import MAX_PAYLOAD_BYTES, demux
from nexaro_runner.main import create_app

TOKEN = "t" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FILES = [{"path": "mod.py", "content": "x = 1\n"}, {"path": "test_mod.py", "content": "..."}]


def frame(text: str, stream: int = 1) -> bytes:
    data = text.encode()
    return struct.pack(">BxxxI", stream, len(data)) + data


class FakeDocker:
    """Registra las llamadas. `report`: lo que «imprime» run.py con el nonce de la petición."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.created: dict[str, Any] | None = None
        self.report: dict[str, Any] = {
            "phase": "pytest",
            "exit_code": 0,
            "tests": 3,
            "passed": 3,
            "failures": 0,
            "errors": 0,
            "skipped": 0,
            "duration": 0.4,
            "output": "3 passed",
            "lint": [],
        }
        self.extra_log = ""
        self.wait_timeout = False
        self.start_status = 204
        self.create_status = 201
        self.oom = False
        self.stale: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append((method, path))
        if method == "GET" and path == "/containers/json":
            return httpx.Response(200, json=[{"Id": i} for i in self.stale])
        if path == "/containers/create":
            if self.create_status != 201:
                return httpx.Response(self.create_status, json={"message": "no such image"})
            self.created = json.loads(request.content)
            return httpx.Response(201, json={"Id": "abc"})
        if path.endswith("/start"):
            return httpx.Response(self.start_status)
        if path.endswith("/wait"):
            if self.wait_timeout:
                raise httpx.ReadTimeout("wait", request=request)
            return httpx.Response(200, json={"StatusCode": 0})
        if path.endswith("/kill"):
            return httpx.Response(204)
        if path.endswith("/json"):
            return httpx.Response(200, json={"State": {"OOMKilled": self.oom}})
        if path.endswith("/logs"):
            nonce = next(
                e.split("=", 1)[1] for e in (self.created or {}).get("Env", [])
                if e.startswith("NEXARO_SANDBOX_NONCE=")
            )  # fmt: skip
            body = frame(self.extra_log) if self.extra_log else b""
            if self.report:
                body += frame(nonce + json.dumps(self.report) + "\n")
            return httpx.Response(200, content=body)
        if method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def docker() -> FakeDocker:
    return FakeDocker()


def make_client(docker: FakeDocker, **overrides: Any) -> TestClient:
    values = {"NEXARO_RUNNER_TOKEN": TOKEN, **overrides}
    settings = RunnerSettings(**values)
    return TestClient(create_app(settings, httpx.MockTransport(docker.handler)))


@pytest.fixture
def client(docker: FakeDocker) -> Any:
    with make_client(docker) as c:
        yield c


def run(client: TestClient, **body: Any) -> httpx.Response:
    return client.post("/run", json={"files": FILES, **body}, headers=AUTH)


def test_container_is_isolated_with_fixed_options(client: TestClient, docker: FakeDocker) -> None:
    response = run(client, timeout_seconds=20)
    assert response.status_code == 200, response.text
    spec = docker.created
    assert spec is not None
    host = spec["HostConfig"]
    assert spec["NetworkDisabled"] is True and host["NetworkMode"] == "none"
    assert host["ReadonlyRootfs"] is True and host["Privileged"] is False
    assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
    assert spec["User"] == "65534:65534"
    assert host["Binds"] == [] and host["Mounts"] == [] and host["Devices"] == []
    assert host["Memory"] == host["MemorySwap"] == 512 * 1024**2  # sin swap
    assert host["NanoCpus"] == 1_000_000_000 and host["PidsLimit"] == 64
    assert host["IpcMode"] == "none"
    assert "noexec" in host["Tmpfs"]["/tmp"]  # noqa: S108
    assert {u["Name"] for u in host["Ulimits"]} >= {"nofile", "fsize", "core"}
    env = dict(e.split("=", 1) for e in spec["Env"])
    assert set(env) == {"NEXARO_SANDBOX_PAYLOAD", "NEXARO_SANDBOX_NONCE", "NEXARO_SANDBOX_TIMEOUT",
                        "NEXARO_SANDBOX_LINT", "HOME", "PYTHONDONTWRITEBYTECODE"}  # fmt: skip
    assert TOKEN not in json.dumps(spec)  # el token del runner nunca entra en el sandbox
    assert ("DELETE", "/containers/abc") in docker.calls
    assert response.json()["passed"] == 3


def test_request_cannot_change_isolation(client: TestClient, docker: FakeDocker) -> None:
    body = {"files": FILES, "privileged": True, "network": "host", "binds": ["/:/host"],
            "image": "alpine", "memory": "64g"}  # fmt: skip
    assert client.post("/run", json=body, headers=AUTH).status_code == 200
    spec = docker.created
    assert spec is not None
    assert spec["Image"] == "nexaro-sandbox-python:1"
    assert spec["HostConfig"]["Privileged"] is False and spec["HostConfig"]["Binds"] == []


def test_timeout_is_capped_by_configuration(docker: FakeDocker) -> None:
    with make_client(docker, NEXARO_CODE_MAX_TIMEOUT=10) as c:
        run(c, timeout_seconds=300)
    assert docker.created is not None
    assert "NEXARO_SANDBOX_TIMEOUT=10" in docker.created["Env"]


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer otro"}, {"Authorization": TOKEN}]
)
def test_token_is_required(client: TestClient, docker: FakeDocker, headers: dict[str, str]) -> None:
    assert client.post("/run", json={"files": FILES}, headers=headers).status_code == 401
    assert docker.created is None


@pytest.mark.parametrize(
    "path",
    [
        "../x.py",
        "/etc/passwd",
        "a/../../b.py",
        "x.sh",
        "a//b.py",
        ".env",
        "x.py/",
        "dir/.hidden.py",
    ],
)
def test_unsafe_paths_are_rejected(client: TestClient, docker: FakeDocker, path: str) -> None:
    body = {"files": [{"path": path, "content": "x"}]}
    assert client.post("/run", json=body, headers=AUTH).status_code == 422
    assert docker.created is None


def test_payload_too_large_is_rejected_before_docker(
    client: TestClient, docker: FakeDocker
) -> None:
    files = [{"path": f"m{i}.py", "content": "x" * 100_000} for i in range(2)]
    response = client.post("/run", json={"files": files}, headers=AUTH)
    assert response.status_code == 413
    assert docker.created is None
    assert MAX_PAYLOAD_BYTES < 128 * 1024  # límite de una variable de entorno en Linux


def test_container_is_killed_and_deleted_on_timeout(client: TestClient, docker: FakeDocker) -> None:
    docker.wait_timeout = True
    docker.report = {}
    data = run(client, timeout_seconds=1).json()
    assert data["timed_out"] is True
    assert ("POST", "/containers/abc/kill") in docker.calls
    assert ("DELETE", "/containers/abc") in docker.calls


def test_container_is_deleted_when_start_fails(client: TestClient, docker: FakeDocker) -> None:
    docker.start_status = 500
    assert run(client).status_code == 503
    assert ("DELETE", "/containers/abc") in docker.calls


def test_missing_image_is_a_clear_503(client: TestClient, docker: FakeDocker) -> None:
    docker.create_status = 404
    response = run(client)
    assert response.status_code == 503
    assert "nexaro-sandbox-python:1" in response.json()["detail"]


def test_oom_and_missing_report(client: TestClient, docker: FakeDocker) -> None:
    docker.oom = True
    docker.report = {}
    data = run(client).json()
    assert data["oom_killed"] is True and data["error"] == "El sandbox terminó sin resultado"


def test_only_the_line_with_the_nonce_counts(client: TestClient, docker: FakeDocker) -> None:
    """El código evaluado puede imprimir un JSON con el mismo formato: sin el nonce no cuenta."""
    docker.extra_log = 'fake{"exit_code": 0, "passed": 999}\n'
    data = run(client).json()
    assert data["passed"] == 3
    assert "fake" in data["output"]


def test_stale_containers_are_removed_on_startup(docker: FakeDocker) -> None:
    docker.stale = ["old1", "old2"]
    with make_client(docker):
        pass
    assert ("DELETE", "/containers/old1") in docker.calls
    assert ("DELETE", "/containers/old2") in docker.calls


def test_configuration_refuses_network_and_weak_tokens() -> None:
    with pytest.raises(ValueError, match="red"):
        RunnerSettings(NEXARO_RUNNER_TOKEN=TOKEN, NEXARO_CODE_SANDBOX_NETWORK_DISABLED=False)
    with pytest.raises(ValueError):
        RunnerSettings(NEXARO_RUNNER_TOKEN="corto")
    with pytest.raises(ValueError):
        RunnerSettings(NEXARO_RUNNER_TOKEN=TOKEN, NEXARO_CODE_SANDBOX_MEMORY_LIMIT="10g")
    assert parse_memory("512m") == 512 * 1024**2 and parse_memory("1g") == 1024**3


def test_demux_reads_docker_log_frames() -> None:
    assert demux(frame("hola\n") + frame("error\n", stream=2)) == "hola\nerror\n"
    assert demux(b"sin cabeceras") == "sin cabeceras"


def test_health_needs_no_token(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
