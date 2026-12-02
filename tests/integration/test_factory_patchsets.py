"""API de propuestas y aprobaciones de PatchSets."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

Factory = Callable[..., TestClient]


def _project(client: TestClient) -> str:
    response = client.post("/api/projects", json={"name": "Patch workspace"}, headers=HEADERS)
    assert response.status_code == 201
    return response.json()["id"]


def test_patchset_requires_review_and_hash_bound_approval(logged_in: Factory) -> None:
    user = logged_in("patch-owner@example.com")
    project_id = _project(user)
    base = f"/api/factory/projects/{project_id}/patchsets"
    created = user.post(
        base,
        json={
            "task_id": "task-123",
            "operations": [{"operation": "add", "path": "src/app.py", "content": "print('safe')"}],
        },
        headers=HEADERS,
    )
    assert created.status_code == 201
    proposal = created.json()
    assert proposal["status"] == "pending"
    assert proposal["application_enabled"] is False
    assert proposal["execution_enabled"] is False

    review = user.get(f"{base}/{proposal['id']}")
    assert review.status_code == 200
    assert review.json()["operations"][0]["content"] == "print('safe')"

    mismatch = user.post(
        f"{base}/{proposal['id']}/approve", json={"sha256": "0" * 64}, headers=HEADERS
    )
    assert mismatch.status_code == 409

    approved = user.post(
        f"{base}/{proposal['id']}/approve",
        json={"sha256": proposal["sha256"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["approved_only"] is True
    assert approved.json()["application_enabled"] is False
    assert approved.json()["execution_enabled"] is False

    replay = user.post(
        f"{base}/{proposal['id']}/approve",
        json={"sha256": proposal["sha256"]},
        headers=HEADERS,
    )
    assert replay.status_code == 409


def test_patchsets_are_isolated_by_project_owner(logged_in: Factory) -> None:
    owner = logged_in("patch-owner@example.com")
    other = logged_in("patch-other@example.com")
    project_id = _project(owner)
    base = f"/api/factory/projects/{project_id}/patchsets"
    created = owner.post(
        base,
        json={
            "task_id": "task-456",
            "operations": [{"operation": "add", "path": "README.md", "content": "hello"}],
        },
        headers=HEADERS,
    )
    patchset_id = created.json()["id"]
    assert other.get(base).status_code == 404
    assert other.get(f"{base}/{patchset_id}").status_code == 404
    assert (
        other.post(
            f"{base}/{patchset_id}/approve",
            json={"sha256": created.json()["sha256"]},
            headers=HEADERS,
        ).status_code
        == 404
    )


def test_patchset_endpoint_rejects_path_traversal(logged_in: Factory) -> None:
    user = logged_in("patch-validation@example.com")
    project_id = _project(user)
    response = user.post(
        f"/api/factory/projects/{project_id}/patchsets",
        json={
            "task_id": "task-789",
            "operations": [{"operation": "add", "path": "../outside.py", "content": "x"}],
        },
        headers=HEADERS,
    )
    assert response.status_code == 422


def test_approved_patchset_is_immutable_in_database(
    logged_in: Factory, database: "Database"
) -> None:
    import sqlite3

    user = logged_in("patch-immutable@example.com")
    project_id = _project(user)
    base = f"/api/factory/projects/{project_id}/patchsets"
    created = user.post(
        base,
        json={
            "task_id": "task-immutable",
            "operations": [{"operation": "add", "path": "main.py", "content": "print(1)"}],
        },
        headers=HEADERS,
    ).json()
    approved = user.post(
        f"{base}/{created['id']}/approve",
        json={"sha256": created["sha256"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError, match="inmutable"):
        db.execute(
            "UPDATE factory_patchsets SET payload_json = ? WHERE id = ?",
            ('{"tampered":true}', created["id"]),
        )
