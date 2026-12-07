"""API de workspaces (APEX M1): ownership en base de datos antes de tocar el disco, intentos
reales de acceso cruzado entre usuarios y proyectos, traversal, enlaces y auditoría."""

import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity.service import create_user
from products.agent_runtime.workspaces import workspace_key
from tests.conftest import HEADERS, PASSWORD, audit_actions, login

Factory = Callable[..., TestClient]


def _project(client: TestClient, name: str) -> str:
    response = client.post("/api/projects", json={"name": name}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _root(client: TestClient) -> Path:
    return Path(client.app.state.ctx.settings.workspace_root)  # type: ignore[attr-defined]


def _user_id(client: TestClient) -> str:
    return str(client.get("/api/auth/me").json()["user"]["id"])


def _base(project_id: str) -> str:
    return f"/api/projects/{project_id}/workspace"


def _write(client: TestClient, project_id: str, path: str, content: str) -> Any:
    return client.put(
        f"{_base(project_id)}/file", json={"path": path, "content": content}, headers=HEADERS
    )


@pytest.fixture
def owner(logged_in: Factory) -> TestClient:
    return logged_in("ws-owner@example.com")


@pytest.fixture
def outsider(logged_in: Factory) -> TestClient:
    return logged_in("ws-outsider@example.com")


def test_owner_provisions_writes_reads_lists_and_deletes(owner: TestClient) -> None:
    project = _project(owner, "Privado")
    assert owner.get(_base(project)).json()["status"] == "absent"
    assert owner.post(_base(project), headers=HEADERS).status_code == 201
    assert owner.post(_base(project), headers=HEADERS).status_code == 201  # idempotente

    assert _write(owner, project, "src/app.py", "print('hola')\n").json()["size"] == 14
    read = owner.get(f"{_base(project)}/file", params={"path": "src/app.py"}).json()
    assert read["content"] == "print('hola')\n"
    listing = owner.get(f"{_base(project)}/files", params={"path": "src"}).json()
    assert listing["entries"] == [{"name": "app.py", "kind": "file", "size": 14}]
    status = owner.get(_base(project)).json()
    assert status["status"] == "ready" and status["usage"]["bytes"] == 14
    deleted = owner.delete(f"{_base(project)}/file", params={"path": "src/app.py"}, headers=HEADERS)
    assert deleted.status_code == 204

    directories = list(_root(owner).iterdir())
    assert len(directories) == 1
    assert stat.S_IMODE(directories[0].stat().st_mode) == 0o770  # grupo: ejecutor (ADR-0051)


def test_other_user_gets_404_on_every_operation_and_nothing_is_created(
    owner: TestClient, outsider: TestClient
) -> None:
    project = _project(owner, "Privado")
    owner.post(_base(project), headers=HEADERS)
    _write(owner, project, "secret.txt", "solo para el dueño")
    before = sorted(p.name for p in _root(owner).iterdir())

    attempts = [
        outsider.post(_base(project), headers=HEADERS),
        outsider.get(_base(project)),
        outsider.get(f"{_base(project)}/files"),
        outsider.get(f"{_base(project)}/file", params={"path": "secret.txt"}),
        _write(outsider, project, "secret.txt", "sobrescrito"),
        outsider.delete(f"{_base(project)}/file", params={"path": "secret.txt"}, headers=HEADERS),
    ]
    assert [r.status_code for r in attempts] == [404] * 6
    assert all("solo para el dueño" not in r.text for r in attempts)
    assert sorted(p.name for p in _root(owner).iterdir()) == before
    read = owner.get(f"{_base(project)}/file", params={"path": "secret.txt"}).json()
    assert read["content"] == "solo para el dueño"


def test_projects_of_the_same_user_are_isolated(owner: TestClient) -> None:
    first, second = _project(owner, "Uno"), _project(owner, "Dos")
    for project in (first, second):
        owner.post(_base(project), headers=HEADERS)
    _write(owner, first, "notes.md", "del primero")
    assert owner.get(f"{_base(second)}/files").json()["entries"] == []
    missing = owner.get(f"{_base(second)}/file", params={"path": "notes.md"})
    assert missing.status_code == 404


def test_unknown_project_and_unprovisioned_workspace(owner: TestClient) -> None:
    assert owner.get(f"{_base('no-existe')}/files").status_code == 404
    project = _project(owner, "Sin workspace")
    response = owner.get(f"{_base(project)}/files")
    assert response.status_code == 404 and response.json()["detail"] == "Workspace no provisionado"
    assert _write(owner, project, "a.txt", "x").status_code == 404  # no se crea al escribir


@pytest.mark.parametrize(
    "path",
    ["../escape.txt", "a/../../escape.txt", "/etc/passwd", "a\\..\\b", "a\nb", ".", "a//b"],
)
def test_traversal_attempts_are_rejected(owner: TestClient, path: str) -> None:
    project = _project(owner, "Traversal")
    owner.post(_base(project), headers=HEADERS)
    assert _write(owner, project, path, "x").status_code == 400
    assert owner.get(f"{_base(project)}/file", params={"path": path}).status_code == 400
    assert not (_root(owner) / "escape.txt").exists()
    assert not (_root(owner).parent / "escape.txt").exists()


def test_url_encoded_traversal_is_rejected_after_decoding(owner: TestClient) -> None:
    project = _project(owner, "Codificado")
    owner.post(_base(project), headers=HEADERS)
    response = owner.get(f"{_base(project)}/file?path=%2e%2e%2fx")
    assert response.status_code == 400


def test_symlink_planted_in_workspace_is_not_followed(
    owner: TestClient, outsider: TestClient, tmp_path: Path
) -> None:
    project = _project(owner, "Enlaces")
    owner.post(_base(project), headers=HEADERS)
    other = _project(outsider, "Víctima")
    outsider.post(_base(other), headers=HEADERS)
    _write(outsider, other, "private.txt", "de otro usuario")
    victim_dir = _root(owner) / workspace_key(_user_id(outsider), other)
    mine = _root(owner) / workspace_key(_user_id(owner), project)
    os.symlink(victim_dir, mine / "otro")
    os.symlink(tmp_path, mine / "fuera")

    assert (
        owner.get(f"{_base(project)}/file", params={"path": "otro/private.txt"}).status_code == 400
    )
    assert owner.get(f"{_base(project)}/files", params={"path": "otro"}).status_code == 400
    assert _write(owner, project, "fuera/x.txt", "x").status_code == 400
    assert not (tmp_path / "x.txt").exists()
    listing = owner.get(f"{_base(project)}/files").json()["entries"]
    assert {"name": "otro", "kind": "other", "size": None} in listing


def test_limits_are_enforced(settings: Settings, provider: Any) -> None:
    limited = settings.model_copy(update={"agent_workspace_max_file_bytes": 8})
    with TestClient(create_app(limited, chat_provider=provider)) as client:
        user = "ws-limits@example.com"
        with Database(limited.database_path).connect() as db:
            create_user(db, user, PASSWORD, approved=True)
        assert login(client, user).status_code == 200
        project = _project(client, "Límites")
        client.post(_base(project), headers=HEADERS)
        assert _write(client, project, "a.txt", "x" * 9).status_code == 413
        assert _write(client, project, "a.txt", "x" * 8).status_code == 200


def test_binary_file_is_not_returned_as_text(owner: TestClient) -> None:
    project = _project(owner, "Binario")
    owner.post(_base(project), headers=HEADERS)
    mine = _root(owner) / workspace_key(_user_id(owner), project)
    (mine / "img.bin").write_bytes(b"\xff\xfe\x00")
    assert owner.get(f"{_base(project)}/file", params={"path": "img.bin"}).status_code == 415


def test_mutations_require_a_valid_origin_and_a_session(
    owner: TestClient, client: TestClient
) -> None:
    project = _project(owner, "Origen")
    assert owner.post(_base(project)).status_code == 403  # sin cabecera Origin
    assert client.post(_base(project), headers=HEADERS).status_code == 401
    assert client.get(f"{_base(project)}/files").status_code == 401


def test_writes_and_deletes_are_audited_without_content(owner: TestClient, database: Any) -> None:
    project = _project(owner, "Auditado")
    owner.post(_base(project), headers=HEADERS)
    _write(owner, project, "clave.txt", "contenido-secreto-123")
    owner.delete(f"{_base(project)}/file", params={"path": "clave.txt"}, headers=HEADERS)
    actions = audit_actions(database)
    assert "agent_workspace.provision" in actions
    assert "agent_workspace.write" in actions and "agent_workspace.delete" in actions
    with database.connect() as db:
        details = [r["details"] or "" for r in db.execute("SELECT details FROM audit_events")]
    assert not any("contenido-secreto-123" in d for d in details)
