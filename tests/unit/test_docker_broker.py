"""Pruebas del broker Docker: allowlist de rutas y validación de la especificación."""
import httpx
import pytest
from fastapi.testclient import TestClient

from nexaro_runner.config import RunnerSettings
from nexaro_runner.docker_api import DockerSandbox, encode_payload
from nexaro_runner.docker_broker import create_app

TOKEN = "b" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CID = "a" * 64


class DockerFake:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.existing: list[dict[str, str]] = []
        self.owned = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/containers/create":
            return httpx.Response(201, json={"Id": CID, "Warnings": []})
        if request.method == "GET" and request.url.path == f"/containers/{CID}/json":
            labels = {"nexaro.sandbox": "1"} if self.owned else {}
            return httpx.Response(200, json={
                "Name": "/nexaro-sbx-0123456789ab",
                "Config": {"Labels": labels},
            })
        if request.method == "GET" and request.url.path == "/containers/json":
            return httpx.Response(200, json=self.existing)
        if request.method == "POST":
            return httpx.Response(204)
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json={"StatusCode": 0})


@pytest.fixture
def settings() -> RunnerSettings:
    return RunnerSettings(NEXARO_RUNNER_TOKEN=TOKEN)


@pytest.fixture
def docker() -> DockerFake:
    return DockerFake()


@pytest.fixture
def client(settings: RunnerSettings, docker: DockerFake) -> TestClient:
    return TestClient(create_app(settings, httpx.MockTransport(docker)))


def with_payload(spec: dict[str, object], payload: str) -> dict[str, object]:
    env = spec["Env"]
    assert isinstance(env, list)
    spec["Env"] = [
        f"NEXARO_SANDBOX_PAYLOAD={payload}"
        if value.startswith("NEXARO_SANDBOX_PAYLOAD=")
        else value
        for value in env
    ]
    return spec


def valid_spec(settings: RunnerSettings) -> dict[str, object]:
    sandbox = DockerSandbox(settings, httpx.MockTransport(lambda request: httpx.Response(200)))
    payload = encode_payload([{"path": "main.py", "content": "print('ok')"}])
    return sandbox.container_spec(payload, "c" * 32, 30, True)


def test_create_accepts_only_the_fixed_sandbox_spec(
    client: TestClient, settings: RunnerSettings, docker: DockerFake
) -> None:
    response = client.post(
        "/containers/create?name=nexaro-sbx-0123456789ab",
        json=valid_spec(settings),
        headers=AUTH,
    )
    assert response.status_code == 201, response.text
    assert docker.calls == [("GET", "/containers/json"), ("POST", "/containers/create")]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("Privileged", True),
        ("NetworkMode", "host"),
        ("Binds", ["/:/host"]),
        ("CapAdd", ["SYS_ADMIN"]),
    ],
)
def test_create_rejects_host_escape_options(
    client: TestClient, settings: RunnerSettings, docker: DockerFake,
    field: str,
    value: object,
) -> None:
    spec = valid_spec(settings)
    host = dict(spec["HostConfig"])  # type: ignore[arg-type]
    host[field] = value
    spec["HostConfig"] = host
    response = client.post(
        "/containers/create?name=nexaro-sbx-0123456789ab", json=spec, headers=AUTH
    )
    assert response.status_code == 422
    assert docker.calls == []


def test_create_rejects_wrong_image_and_command(
    client: TestClient, settings: RunnerSettings, docker: DockerFake
) -> None:
    for key, value in (("Image", "alpine:latest"), ("Cmd", ["sh", "-c", "id"])):
        spec = valid_spec(settings)
        spec[key] = value
        response = client.post(
            "/containers/create?name=nexaro-sbx-0123456789ab", json=spec, headers=AUTH
        )
        assert response.status_code == 422
    assert docker.calls == []


def test_authentication_is_required(client: TestClient, docker: DockerFake) -> None:
    response = client.get("/containers/json")
    assert response.status_code == 401
    assert docker.calls == []


@pytest.mark.parametrize("path", ["/images/json", "/exec/abc/start", "/volumes", "/system/info"])
def test_unapproved_docker_routes_are_not_forwarded(
    client: TestClient, docker: DockerFake, path: str
) -> None:
    response = client.get(path, headers=AUTH)
    assert response.status_code == 404
    assert docker.calls == []


def test_container_operations_allow_only_owned_labeled_containers(
    client: TestClient, docker: DockerFake
) -> None:
    response = client.post(f"/containers/{CID}/start", headers=AUTH)
    assert response.status_code == 204
    assert docker.calls == [
        ("GET", f"/containers/{CID}/json"),
        ("POST", f"/containers/{CID}/start"),
    ]


def test_container_ids_are_validated_before_inspection(
    client: TestClient, docker: DockerFake
) -> None:
    response = client.post("/containers/../../images/create/start", headers=AUTH)
    assert response.status_code in {404, 405}
    assert docker.calls == []



def test_broker_rejects_creation_when_capacity_is_full(
    client: TestClient, settings: RunnerSettings, docker: DockerFake
) -> None:
    docker.existing = [{"Id": CID}]
    response = client.post(
        "/containers/create?name=nexaro-sbx-0123456789ab",
        json=valid_spec(settings),
        headers=AUTH,
    )
    assert response.status_code == 429
    assert docker.calls == [("GET", "/containers/json")]

def test_create_rejects_payload_path_traversal(
    client: TestClient, settings: RunnerSettings, docker: DockerFake
) -> None:
    spec = valid_spec(settings)
    payload = encode_payload([{"path": "../escape.py", "content": "print('x')"}])
    spec = with_payload(spec, payload)
    response = client.post(
        "/containers/create?name=nexaro-sbx-0123456789ab", json=spec, headers=AUTH
    )
    assert response.status_code == 422
    assert docker.calls == []


def test_create_rejects_non_normalized_and_duplicate_payload_paths(
    client: TestClient, settings: RunnerSettings, docker: DockerFake
) -> None:
    for files in (
        [{"path": "src//main.py", "content": "x = 1"}],
        [
            {"path": "src/main.py", "content": "x = 1"},
            {"path": "SRC/main.py", "content": "x = 2"},
        ],
    ):
        spec = valid_spec(settings)
        payload = encode_payload(files)
        spec = with_payload(spec, payload)
        response = client.post(
            "/containers/create?name=nexaro-sbx-0123456789ab", json=spec, headers=AUTH
        )
        assert response.status_code == 422
    assert docker.calls == []


def test_duplicate_query_parameters_are_rejected(
    client: TestClient, docker: DockerFake
) -> None:
    response = client.get("/containers/json?all=1&all=1", headers=AUTH)
    assert response.status_code == 400
    assert docker.calls == []


def test_container_operations_reject_unowned_containers(
    client: TestClient, docker: DockerFake
) -> None:
    docker.owned = False
    response = client.post(f"/containers/{CID}/start", headers=AUTH)
    assert response.status_code == 404
    assert docker.calls == [("GET", f"/containers/{CID}/json")]
