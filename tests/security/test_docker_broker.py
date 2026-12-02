"""Security tests for the Docker API broker allowlist."""
import httpx
import pytest
from fastapi.testclient import TestClient

from nexaro_docker_broker.main import create_app

TOKEN = "broker-test-token-" + "x" * 32
IMAGE = "nexaro-sandbox-python:1"
CONTAINER_ID = "a" * 64


class FakeDocker:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.list_items: list[dict] = []
        self.inspect_data: dict = {
            "Config": {"Image": IMAGE, "Labels": {"nexaro.sandbox": "1"}}
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path == "/containers/json":
            return httpx.Response(200, json=self.list_items)
        if request.method == "GET" and request.url.path.endswith("/json"):
            return httpx.Response(200, json=self.inspect_data)
        if request.method == "POST" and request.url.path == "/containers/create":
            return httpx.Response(201, json={"Id": CONTAINER_ID})
        if request.method == "POST":
            return httpx.Response(204)
        if request.method == "DELETE":
            return httpx.Response(204)
        if request.method == "GET" and request.url.path.endswith("/logs"):
            return httpx.Response(200, content=b"")
        return httpx.Response(404)


@pytest.fixture
def docker() -> FakeDocker:
    return FakeDocker()


@pytest.fixture
def client(docker: FakeDocker):
    app = create_app(
        token=TOKEN, image=IMAGE, memory_bytes=512 * 1024**2,
        cpu_nanos=1_000_000_000, pids_limit=64,
        transport=httpx.MockTransport(docker),
    )
    with TestClient(app) as test_client:
        yield test_client


def create_spec() -> dict:
    return {
        "Image": IMAGE,
        "Cmd": ["python", "-I", "-B", "/opt/nexaro/run.py"],
        "Env": [
            "NEXARO_SANDBOX_PAYLOAD=e30=",
            "NEXARO_SANDBOX_NONCE=" + "a" * 32,
            "NEXARO_SANDBOX_TIMEOUT=30",
            "NEXARO_SANDBOX_LINT=1",
            "HOME=/tmp",
            "PYTHONDONTWRITEBYTECODE=1",
        ],
        "User": "65534:65534",
        "WorkingDir": "/tmp",
        "NetworkDisabled": True,
        "AttachStdin": False,
        "OpenStdin": False,
        "Tty": False,
        "Labels": {"nexaro.sandbox": "1"},
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Privileged": False,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "Memory": 512 * 1024**2,
            "MemorySwap": 512 * 1024**2,
            "NanoCpus": 1_000_000_000,
            "PidsLimit": 64,
            "IpcMode": "none",
            "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=64m,mode=1777"},
            "Binds": [],
            "Mounts": [],
            "Devices": [],
            "Ulimits": [
                {"Name": "nofile", "Soft": 256, "Hard": 256},
                {"Name": "fsize", "Soft": 16 * 1024**2, "Hard": 16 * 1024**2},
                {"Name": "core", "Soft": 0, "Hard": 0},
            ],
            "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m"}},
            "AutoRemove": False,
            "RestartPolicy": {"Name": "no"},
        },
    }


def auth() -> dict[str, str]:
    return {"Authorization": f"Bearer {TOKEN}"}


def test_rejects_privileged_container_before_docker(client, docker):
    spec = create_spec()
    spec["HostConfig"]["Privileged"] = True
    response = client.post(
        "/containers/create?name=nexaro-sbx-" + "b" * 12,
        json=spec,
        headers=auth(),
    )
    assert response.status_code == 400
    assert ("POST", "/containers/create") not in docker.calls


def test_rejects_host_mounts_before_docker(client, docker):
    spec = create_spec()
    spec["HostConfig"]["Binds"] = ["/:/host"]
    response = client.post(
        "/containers/create?name=nexaro-sbx-" + "b" * 12,
        json=spec,
        headers=auth(),
    )
    assert response.status_code == 400
    assert not any(path == "/containers/create" for _, path in docker.calls)


def test_allows_only_fixed_sandbox_create_and_lifecycle(client):
    response = client.post(
        "/containers/create?name=nexaro-sbx-" + "b" * 12,
        json=create_spec(),
        headers=auth(),
    )
    assert response.status_code == 201
    assert client.post(f"/containers/{CONTAINER_ID}/start", headers=auth()).status_code == 204
    assert client.get(f"/containers/{CONTAINER_ID}/json", headers=auth()).status_code == 200
    assert client.delete(
        f"/containers/{CONTAINER_ID}?force=1&v=1", headers=auth()
    ).status_code == 204


def test_exec_route_is_not_exposed(client, docker):
    response = client.post(f"/containers/{CONTAINER_ID}/exec", headers=auth())
    assert response.status_code == 404
    assert not any("/exec" in path for _, path in docker.calls)


def test_requires_broker_token(client, docker):
    response = client.get("/containers/json?all=1")
    assert response.status_code == 401
    assert not any(path == "/containers/json" for _, path in docker.calls)


def test_rejects_unmanaged_container_id(client, docker):
    response = client.delete(
        f"/containers/{CONTAINER_ID}?force=1&v=1", headers=auth()
    )
    assert response.status_code == 404
    assert not any(method == "DELETE" for method, _ in docker.calls)


def test_broker_adopts_only_revalidated_sandbox_containers(docker: FakeDocker):
    docker.list_items = [{
        "Id": CONTAINER_ID,
        "Image": IMAGE,
        "Labels": {"nexaro.sandbox": "1"},
    }]
    docker.inspect_data = {
        "Config": {
            "Image": IMAGE,
            "Labels": {"nexaro.sandbox": "1"},
            "User": "65534:65534",
            "Cmd": ["python", "-I", "-B", "/opt/nexaro/run.py"],
        },
        "HostConfig": {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Privileged": False,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "Memory": 512 * 1024**2,
            "MemorySwap": 512 * 1024**2,
            "NanoCpus": 1_000_000_000,
            "PidsLimit": 64,
            "Binds": [],
            "Devices": [],
        },
        "Mounts": [],
    }
    app = create_app(
        token=TOKEN, image=IMAGE, memory_bytes=512 * 1024**2,
        cpu_nanos=1_000_000_000, pids_limit=64,
        transport=httpx.MockTransport(docker),
    )
    with TestClient(app) as test_client:
        response = test_client.delete(
            f"/containers/{CONTAINER_ID}?force=1&v=1", headers=auth()
        )
    assert response.status_code == 204
    assert ("DELETE", f"/containers/{CONTAINER_ID}") in docker.calls


def test_broker_does_not_adopt_privileged_container(docker: FakeDocker):
    docker.list_items = [{
        "Id": CONTAINER_ID,
        "Image": IMAGE,
        "Labels": {"nexaro.sandbox": "1"},
    }]
    docker.inspect_data = {
        "Config": {
            "Image": IMAGE,
            "Labels": {"nexaro.sandbox": "1"},
            "User": "65534:65534",
            "Cmd": ["python", "-I", "-B", "/opt/nexaro/run.py"],
        },
        "HostConfig": {"Privileged": True},
        "Mounts": [],
    }
    app = create_app(
        token=TOKEN, image=IMAGE, memory_bytes=512 * 1024**2,
        cpu_nanos=1_000_000_000, pids_limit=64,
        transport=httpx.MockTransport(docker),
    )
    with TestClient(app) as test_client:
        response = test_client.delete(
            f"/containers/{CONTAINER_ID}?force=1&v=1", headers=auth()
        )
    assert response.status_code == 404
    assert not any(method == "DELETE" for method, _ in docker.calls)
