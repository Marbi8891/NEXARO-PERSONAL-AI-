"""API de ejecución (APEX M3, opción B) con un ejecutor real en un socket Unix.

Comprueba la cadena completa:

- La ruta no existe si la ejecución está desactivada.
- Hace falta sesión y `Origin` válido.
- El proyecto debe ser propio.
- Hace falta una aprobación decidida para EXACTAMENTE esa operación; es de un solo uso.
- El ejecutor aplica el sandbox.
- La auditoría se registra sin argumentos ni salida.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from products.agent_runtime.executor import Attestation, Executor, ExecutorConfig, bind
from products.agent_runtime.process import landlock_abi
from tests.agent_sandbox import EXTRA_READ_ONLY, SEARCH_PATH
from tests.conftest import HEADERS, ORIGIN, audit_actions

pytestmark = [
    pytest.mark.skipif(os.name != "posix", reason="solo POSIX"),
    pytest.mark.skipif(landlock_abi() < 1, reason="el kernel no ofrece Landlock"),
]

Factory = Callable[..., TestClient]
RUN = {"operation": "python.run", "params": {"path": "main.py"}}


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        AGENT_WORKSPACE_ROOT=tmp_path / "workspaces",
        AGENT_EXECUTION_ENABLED=True,
        AGENT_EXECUTOR_SOCKET=str(tmp_path / "executor.sock"),
        AGENT_EXECUTION_TIMEOUT_SECONDS=10,
    )


@pytest.fixture
def executor(settings: Settings) -> Iterator[Executor]:
    settings.workspace_root.mkdir(parents=True, exist_ok=True)
    config = ExecutorConfig(
        workspace_root=settings.workspace_root,
        socket_path=Path(settings.agent_executor_socket),
        peer_uid=os.getuid(),
        search_path=SEARCH_PATH,
        extra_read_only=EXTRA_READ_ONLY,
    )
    instance = Executor(config, Attestation({"test": True}))
    server = bind(config.socket_path)

    def loop() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                instance.serve_connection(conn)

    threading.Thread(target=loop, daemon=True).start()
    yield instance
    server.close()


@pytest.fixture
def alice(logged_in: Factory, executor: Executor) -> TestClient:
    return logged_in("exec-alice@example.com")


@pytest.fixture
def bob(logged_in: Factory, executor: Executor) -> TestClient:
    return logged_in("exec-bob@example.com")


def _project_with_script(client: TestClient, code: str = "print('hola')\n") -> str:
    project = client.post("/api/projects", json={"name": "P"}, headers=HEADERS).json()["id"]
    assert client.post(f"/api/projects/{project}/workspace", headers=HEADERS).status_code == 201
    written = client.put(
        f"/api/projects/{project}/workspace/file",
        json={"path": "main.py", "content": code},
        headers=HEADERS,
    )
    assert written.status_code == 200, written.text
    return str(project)


def _approved(client: TestClient, project: str, operation: str, params: dict[str, Any]) -> str:
    item = client.post(
        f"/api/projects/{project}/approvals",
        json={"tool": "python", "operation": operation, "params": params},
        headers=HEADERS,
    ).json()
    assert client.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS).status_code == 200
    return str(item["id"])


def _execute(client: TestClient, project: str, approval: str, **body: Any) -> Any:
    return client.post(
        f"/api/projects/{project}/executions",
        json={"approval_id": approval, **RUN, **body},
        headers=HEADERS,
    )


def test_approved_operation_runs_once(alice: TestClient, database: Database) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    done = _execute(alice, project, approval)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["exit_code"] == 0 and body["stdout"] == "hola\n" and not body["timed_out"]
    replay = _execute(alice, project, approval)
    assert replay.status_code == 403  # de un solo uso
    assert alice.get(f"/api/approvals/{approval}").json()["status"] == "used"
    actions = audit_actions(database)
    assert actions.count("agent_execution.run") == 2


def test_output_written_by_the_job_is_readable_through_the_workspace_api(
    alice: TestClient,
) -> None:
    project = _project_with_script(alice, "open('result.txt', 'w').write('42')\n")
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    assert _execute(alice, project, approval).json()["exit_code"] == 0
    read = alice.get(f"/api/projects/{project}/workspace/file", params={"path": "result.txt"})
    assert read.status_code == 200 and read.json()["content"] == "42"


def test_approval_for_other_params_does_not_authorize(alice: TestClient) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    changed = _execute(alice, project, approval, params={"path": "main.py", "args": ["x"]})
    assert changed.status_code == 403
    other_op = _execute(alice, project, approval, operation="python.unittest", params={})
    assert other_op.status_code == 403


def test_pending_or_rejected_approval_does_not_run(alice: TestClient) -> None:
    project = _project_with_script(alice)
    pending = alice.post(
        f"/api/projects/{project}/approvals",
        json={"tool": "python", **RUN},
        headers=HEADERS,
    ).json()["id"]
    assert _execute(alice, project, pending).status_code == 403
    alice.post(f"/api/approvals/{pending}/reject", headers=HEADERS)
    assert _execute(alice, project, pending).status_code == 403


def test_client_flags_cannot_replace_the_approval(alice: TestClient) -> None:
    project = _project_with_script(alice)
    forged = _execute(alice, project, "no-existe", approved=True)
    assert forged.status_code == 403


def test_another_user_cannot_run_in_my_project(alice: TestClient, bob: TestClient) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    assert _execute(bob, project, approval).status_code == 404
    # La aprobación de Alice sigue intacta.
    assert alice.get(f"/api/approvals/{approval}").json()["status"] == "approved"


def test_job_cannot_read_another_project_workspace(alice: TestClient, bob: TestClient) -> None:
    secret_project = _project_with_script(bob, "print('nada')\n")
    bob.put(
        f"/api/projects/{secret_project}/workspace/file",
        json={"path": "secret.txt", "content": "de bob"},
        headers=HEADERS,
    )
    code = (
        "import os\n"
        "root = os.path.dirname(os.getcwd())\n"
        "try:\n"
        "    print(os.listdir(root))\n"
        "except OSError:\n"
        "    print('denied')\n"
    )
    project = _project_with_script(alice, code)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    assert _execute(alice, project, approval).json()["stdout"] == "denied\n"


def test_invalid_operation_is_rejected_before_consuming(alice: TestClient) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "../x.py"})
    assert _execute(alice, project, approval, params={"path": "../x.py"}).status_code == 422
    assert alice.get(f"/api/approvals/{approval}").json()["status"] == "approved"
    shell = _execute(alice, project, approval, operation="shell")
    assert shell.status_code == 422


def test_requires_origin_and_session(alice: TestClient, client: TestClient) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    no_origin = alice.post(
        f"/api/projects/{project}/executions", json={"approval_id": approval, **RUN}
    )
    assert no_origin.status_code == 403
    anonymous = client.post(
        f"/api/projects/{project}/executions",
        json={"approval_id": approval, **RUN},
        headers=HEADERS,
    )
    assert anonymous.status_code == 401
    assert alice.get(f"/api/approvals/{approval}").json()["status"] == "approved"


def test_status_reports_the_executor_attestation(alice: TestClient) -> None:
    status = alice.get("/api/agent/execution").json()
    assert status == {
        "enabled": True,
        "executor": {"reachable": True, "verified": True, "checks": {"test": True}},
    }


def test_unavailable_executor_is_503_and_burns_the_approval(
    alice: TestClient, executor: Executor, settings: Settings
) -> None:
    project = _project_with_script(alice)
    approval = _approved(alice, project, "python.run", {"path": "main.py"})
    Path(settings.agent_executor_socket).unlink()
    assert _execute(alice, project, approval).status_code == 503
    assert alice.get(f"/api/approvals/{approval}").json()["status"] == "used"
    assert alice.get("/api/agent/execution").json()["executor"] == {"reachable": False}
