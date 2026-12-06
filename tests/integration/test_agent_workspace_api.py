"""El endpoint de workspace aplica ownership antes de crear cualquier directorio."""

import stat
from collections.abc import Callable
from pathlib import Path

from fastapi.testclient import TestClient

from tests.conftest import HEADERS

Factory = Callable[..., TestClient]


def _create_project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_workspace_is_provisioned_only_for_project_owner(
    logged_in: Factory, tmp_path: Path
) -> None:
    owner = logged_in("workspace-owner@example.com")
    outsider = logged_in("workspace-outsider@example.com")
    project_id = _create_project(owner, "Privado")

    response = owner.post(f"/api/projects/{project_id}/workspace", headers=HEADERS)
    assert response.status_code == 201
    assert response.json() == {"project_id": project_id, "status": "ready"}

    root = Path(owner.app.state.ctx.database.path).parent / "agent-workspaces"
    directories = list(root.iterdir())
    assert len(directories) == 1
    assert stat.S_IMODE(directories[0].stat().st_mode) == 0o700

    denied = outsider.post(f"/api/projects/{project_id}/workspace", headers=HEADERS)
    assert denied.status_code == 404
    assert len(list(root.iterdir())) == 1


def test_workspace_provisioning_is_idempotent(logged_in: Factory) -> None:
    owner = logged_in("workspace-idempotent@example.com")
    project_id = _create_project(owner, "Idempotente")
    path = f"/api/projects/{project_id}/workspace"

    first = owner.post(path, headers=HEADERS)
    second = owner.post(path, headers=HEADERS)

    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    root = Path(owner.app.state.ctx.database.path).parent / "agent-workspaces"
    assert len(list(root.iterdir())) == 1


def test_workspace_provisioning_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/projects/not-a-project/workspace", headers=HEADERS
    )
    assert response.status_code == 401
