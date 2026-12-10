"""Workspace Broker y Patch Engine: aprobación ligada al hash y aplicación desde el backend."""

import hashlib
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from products.factory import patch_engine
from tests.conftest import HEADERS

BASE = "/api/workspaces"


def sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_workspace(client: TestClient) -> dict[str, Any]:
    response = client.post(BASE, json={"name": "Proyecto de prueba"}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_patch_is_not_written_until_approved_and_applied(logged_in: Any, settings: Any) -> None:
    ana = logged_in("patch-owner@example.com")
    workspace = create_workspace(ana)
    workspace_path = settings.workspace_root / workspace["relative_path"]
    content = "print('hola desde NEXARO')\n"
    proposal = {
        "summary": "Añadir un ejemplo Python",
        "task_id": "task-123",
        "operations": [
            {
                "operation": "add",
                "path": "src/main.py",
                "content": content,
                "content_sha256": sha(content),
                "base_sha256": None,
                "reason": "Crear el punto de entrada inicial",
            }
        ],
    }
    response = ana.post(f"{BASE}/{workspace['id']}/patches", json=proposal, headers=HEADERS)
    assert response.status_code == 201, response.text
    patch = response.json()
    assert patch["status"] == "pending_approval"
    assert patch["patch"]["schema_version"] == 1
    assert not (workspace_path / "src" / "main.py").exists()
    details = ana.get(f"{BASE}/{workspace['id']}/patches/{patch['id']}")
    assert details.status_code == 200
    assert "+print('hola desde NEXARO')" in details.json()["diff"]
    rejected = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert rejected.status_code == 422
    assert not (workspace_path / "src" / "main.py").exists()
    approved = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200
    applied = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied"
    assert (workspace_path / "src" / "main.py").read_text(encoding="utf-8") == content
    read = ana.get(f"{BASE}/{workspace['id']}/files/content", params={"path": "src/main.py"})
    assert read.status_code == 200
    assert read.json()["sha256"] == sha(content)


@pytest.mark.skipif(os.name != "posix", reason="los permisos POSIX se validan en Linux")
def test_patch_recovery_backups_are_private(
    logged_in: Any, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = logged_in("patch-backup-permissions@example.com")
    workspace = create_workspace(ana)
    target = settings.workspace_root / workspace["relative_path"] / "main.py"
    original = "value = 1\\n"
    proposed = "value = 2\\n"
    target.write_text(original, encoding="utf-8")
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "Comprobar permisos de recuperación",
            "operations": [
                {
                    "operation": "modify",
                    "path": "main.py",
                    "content": proposed,
                    "content_sha256": sha(proposed),
                    "base_sha256": sha(original),
                    "reason": "Verificar que el backup queda privado",
                }
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text
    patch = response.json()
    approved = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200, approved.text

    # Conserva la copia tras la aplicación para poder comprobar sus permisos.
    monkeypatch.setattr(patch_engine.shutil, "rmtree", lambda *_args, **_kwargs: None)
    applied = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert applied.status_code == 200, applied.text

    backup_root = settings.database_path.parent / "patch_backups"
    backup_dir = backup_root / patch["id"]
    files_dir = backup_dir / "files"
    backup_file = files_dir / "main.py"
    manifest = backup_dir / "manifest.json"
    assert backup_root.stat().st_mode & 0o777 == 0o700
    assert backup_dir.stat().st_mode & 0o777 == 0o700
    assert files_dir.stat().st_mode & 0o777 == 0o700
    assert backup_file.stat().st_mode & 0o777 == target.stat().st_mode & 0o777
    assert manifest.stat().st_mode & 0o777 == 0o600


def test_patch_hash_cannot_be_changed_after_approval(logged_in: Any) -> None:
    ana = logged_in("patch-hash@example.com")
    workspace = create_workspace(ana)
    content = "x = 1\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "Añadir archivo",
            "operations": [
                {
                    "operation": "add",
                    "path": "x.py",
                    "content": content,
                    "content_sha256": sha(content),
                    "base_sha256": None,
                    "reason": "Prueba",
                }
            ],
        },
        headers=HEADERS,
    )
    patch = response.json()
    wrong = "0" * 64
    approved = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
        json={"patch_hash": wrong},
        headers=HEADERS,
    )
    assert approved.status_code == 422
    details = ana.get(f"{BASE}/{workspace['id']}/patches/{patch['id']}")
    assert details.json()["status"] == "pending_approval"


def test_stale_base_file_conflicts_instead_of_overwriting(logged_in: Any, settings: Any) -> None:
    ana = logged_in("patch-conflict@example.com")
    workspace = create_workspace(ana)
    target = settings.workspace_root / workspace["relative_path"] / "main.py"
    target.write_text("value = 1\n", encoding="utf-8")
    proposed = "value = 2\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "Actualizar valor",
            "operations": [
                {
                    "operation": "modify",
                    "path": "main.py",
                    "content": proposed,
                    "content_sha256": sha(proposed),
                    "base_sha256": sha("value = 1\n"),
                    "reason": "Actualizar el valor inicial",
                }
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text
    patch = response.json()
    approved = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200
    target.write_text("value = 99\n", encoding="utf-8")
    applied = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert applied.status_code == 409
    assert target.read_text(encoding="utf-8") == "value = 99\n"
    assert ana.get(f"{BASE}/{workspace['id']}/patches/{patch['id']}").json()["status"] == "conflict"


def test_workspace_and_patch_are_private_to_the_owner(logged_in: Any) -> None:
    ana = logged_in("patch-private-a@example.com")
    bob = logged_in("patch-private-b@example.com")
    workspace = create_workspace(ana)
    assert bob.get(f"{BASE}/{workspace['id']}").status_code == 404
    assert bob.get(f"{BASE}/{workspace['id']}/files").status_code == 404


def test_patch_rejects_traversal_and_protected_paths(logged_in: Any) -> None:
    ana = logged_in("patch-paths@example.com")
    workspace = create_workspace(ana)
    protected_paths = (
        "../outside.py",
        ".env",
        ".git/config",
        "secrets/token.txt",
        "Dockerfile",
        ".github/workflows/ci.yml",
        "compose.dev.yaml",
        ".aws/credentials",
        ".docker/config.json",
        ".kube/config",
        ".terraform/terraform.tfstate",
        ".netrc",
        ".pypirc",
        ".git-credentials",
        "credentials.json",
        "secrets.json",
        "service-account.json",
        "terraform.tfstate.backup",
        "foo/CON.txt",
        "foo/filename.",
    )
    for path in protected_paths:
        content = "x = 1\n"
        response = ana.post(
            f"{BASE}/{workspace['id']}/patches",
            json={
                "summary": "Ruta no permitida",
                "operations": [
                    {
                        "operation": "add",
                        "path": path,
                        "content": content,
                        "content_sha256": sha(content),
                        "base_sha256": None,
                        "reason": "Test",
                    }
                ],
            },
            headers=HEADERS,
        )
        assert response.status_code == 422, (path, response.text)


def test_apply_failure_restores_every_file(
    logged_in: Any, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ana = logged_in("patch-rollback@example.com")
    workspace = create_workspace(ana)
    target = settings.workspace_root / workspace["relative_path"] / "main.py"
    target.write_text("value = 1\\n", encoding="utf-8")
    proposed = "value = 2\\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "Modificar valor",
            "operations": [
                {
                    "operation": "modify",
                    "path": "main.py",
                    "content": proposed,
                    "content_sha256": sha(proposed),
                    "base_sha256": sha("value = 1\\n"),
                    "reason": "Prueba de rollback",
                }
            ],
        },
        headers=HEADERS,
    )
    patch = response.json()
    ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    original_replace = os.replace
    failed = False

    def fail_patch_write(source: Any, destination: Any, **kwargs: Any) -> None:
        nonlocal failed
        if Path(source).name.startswith(".nexaro-patch-") and not failed:
            failed = True
            raise OSError("simulated disk failure")
        original_replace(source, destination, **kwargs)

    monkeypatch.setattr(patch_engine.os, "replace", fail_patch_write)
    applied = ana.post(
        f"{BASE}/{workspace['id']}/patches/{patch['id']}/apply",
        json={"patch_hash": patch["patch_hash"]},
        headers=HEADERS,
    )
    assert applied.status_code == 422
    assert target.read_text(encoding="utf-8") == "value = 1\\n"
    assert ana.get(f"{BASE}/{workspace['id']}/patches/{patch['id']}").json()["status"] == "failed"


def test_workspace_broker_rejects_symlink_targets(logged_in: Any, settings: Any) -> None:
    ana = logged_in("patch-symlink@example.com")
    workspace = create_workspace(ana)
    workspace_path = settings.workspace_root / workspace["relative_path"]
    outside = settings.workspace_root.parent / "outside-secret.txt"
    outside.write_text("secret = True\\n", encoding="utf-8")
    link = workspace_path / "linked.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("el sistema no permite crear enlaces simbólicos en esta ejecución")
    content = "secret = False\\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "No debe seguir enlaces",
            "operations": [
                {
                    "operation": "modify",
                    "path": "linked.py",
                    "content": content,
                    "content_sha256": sha(content),
                    "base_sha256": sha("secret = True\\n"),
                    "reason": "Prueba de enlace simbólico",
                }
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert outside.read_text(encoding="utf-8") == "secret = True\\n"


def test_database_keeps_patch_content_immutable_and_requires_approval(
    logged_in: Any, database: Any
) -> None:
    ana = logged_in("patch-db-guards@example.com")
    workspace = create_workspace(ana)
    content = "x = 1\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "Añadir archivo",
            "operations": [
                {
                    "operation": "add",
                    "path": "main.py",
                    "content": content,
                    "content_sha256": sha(content),
                    "base_sha256": None,
                    "reason": "Prueba de invariantes",
                }
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text
    patch = response.json()
    with database.connect() as db:
        with pytest.raises(sqlite3.IntegrityError, match="contenido"):
            db.execute(
                "UPDATE factory_patch_sets SET patch_json = ? WHERE id = ?",
                ('{"tampered":true}', patch["id"]),
            )
        with pytest.raises(sqlite3.IntegrityError, match="contenido"):
            db.execute(
                "UPDATE factory_patch_sets SET status = 'applied' WHERE id = ?",
                (patch["id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="contenido"):
            db.execute(
                "UPDATE factory_patch_sets SET approved_hash = patch_hash, "
                "approved_at = CURRENT_TIMESTAMP WHERE id = ?",
                (patch["id"],),
            )
    details = ana.get(f"{BASE}/{workspace['id']}/patches/{patch['id']}")
    assert details.status_code == 200
    assert details.json()["status"] == "pending_approval"


def test_workspace_broker_rejects_symlink_parent_directories(logged_in: Any, settings: Any) -> None:
    ana = logged_in("patch-parent-symlink@example.com")
    workspace = create_workspace(ana)
    workspace_path = settings.workspace_root / workspace["relative_path"]
    outside = settings.workspace_root.parent / "outside-workspace"
    outside.mkdir(exist_ok=True)
    target = outside / "should-not-exist.py"
    link = workspace_path / "linked-dir"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("el sistema no permite crear enlaces simbólicos en esta ejecución")
    content = "value = 1\n"
    response = ana.post(
        f"{BASE}/{workspace['id']}/patches",
        json={
            "summary": "No debe atravesar directorios enlazados",
            "operations": [
                {
                    "operation": "add",
                    "path": "linked-dir/should-not-exist.py",
                    "content": content,
                    "content_sha256": sha(content),
                    "base_sha256": None,
                    "reason": "Prueba de enlace en directorio padre",
                }
            ],
        },
        headers=HEADERS,
    )
    assert response.status_code == 422
    assert not target.exists()


def test_workspaces_cannot_overlap_between_users(logged_in: Any, settings: Any) -> None:
    ana = logged_in("workspace-overlap-a@example.com")
    bob = logged_in("workspace-overlap-b@example.com")
    owned = create_workspace(ana)
    owned_path = settings.workspace_root / owned["relative_path"]
    assert owned_path.is_dir()

    # El cliente no puede elegir una ruta, ni siquiera una que se solape con otro usuario.
    rejected = bob.post(
        BASE,
        json={"name": "Workspace anidado", "relative_path": owned["relative_path"] + "/child"},
        headers=HEADERS,
    )
    assert rejected.status_code == 422
    assert bob.get(f"{BASE}/{owned['id']}").status_code == 404


def test_database_rejects_overlapping_workspace_registration(logged_in: Any, database: Any) -> None:
    ana = logged_in("workspace-overlap-db-a@example.com")
    bob = logged_in("workspace-overlap-db-b@example.com")
    workspace = create_workspace(ana)
    other_owner = bob.get("/api/auth/me").json()["user"]["id"]
    with database.connect() as db:
        owner = other_owner
        with pytest.raises(sqlite3.IntegrityError, match="solaparse"):
            db.execute(
                "INSERT INTO factory_workspaces "
                "(id, owner_user_id, project_id, relative_path, relative_path_key, name) "
                "VALUES (?, ?, NULL, ?, ?, ?)",
                (
                    "workspace-overlap-test-id",
                    owner,
                    workspace["relative_path"] + "/nested",
                    (workspace["relative_path"] + "/nested").casefold(),
                    "Workspace solapado",
                ),
            )
        with pytest.raises(sqlite3.IntegrityError, match="solaparse"):
            db.execute(
                "INSERT INTO factory_workspaces "
                "(id, owner_user_id, project_id, relative_path, relative_path_key, name) "
                "VALUES (?, ?, NULL, ?, ?, ?)",
                (
                    "workspace-invalid-key-test-id",
                    owner,
                    "independent-workspace",
                    "forged-key",
                    "Workspace con clave inválida",
                ),
            )


def test_descriptor_writes_reject_symlink_parent_and_create_nested_directories(
    tmp_path: Path,
) -> None:
    root = tmp_path / "workspaces"
    workspace = root / "owner"
    workspace.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("el sistema no permite crear enlaces simbólicos en esta ejecución")

    with pytest.raises(patch_engine.PatchError):
        patch_engine._write_workspace_file_at(
            root, "owner", "linked/escaped.py", b"safe = False\\n", 0o644
        )
    assert not (outside / "escaped.py").exists()

    assert not patch_engine._workspace_file_exists_at(root, "owner", "src/main.py")
    patch_engine._write_workspace_file_at(root, "owner", "src/main.py", b"safe = True\\n", 0o644)
    written, mode = patch_engine._read_workspace_file_at(root, "owner", "src/main.py")
    assert written == b"safe = True\\n"
    assert mode == 0o644


def test_workspace_listing_uses_no_follow_directory_descriptors(
    logged_in: Any, settings: Any
) -> None:
    ana = logged_in("patch-listing-symlink@example.com")
    workspace = create_workspace(ana)
    workspace_path = settings.workspace_root / workspace["relative_path"]
    outside = settings.workspace_root.parent / "outside-listing"
    outside.mkdir(exist_ok=True)
    (outside / "private.txt").write_text("private", encoding="utf-8")
    link = workspace_path / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("el sistema no permite crear enlaces simbólicos en esta ejecución")

    listing = ana.get(f"{BASE}/{workspace['id']}/files")
    assert listing.status_code == 200, listing.text
    assert all(item["path"] != "linked" for item in listing.json()["files"])
    nested = ana.get(f"{BASE}/{workspace['id']}/files", params={"path": "linked"})
    assert nested.status_code == 422


def test_descriptor_add_is_exclusive_and_never_recreates_missing_workspace(
    tmp_path: Path,
) -> None:
    root = tmp_path / "workspaces"
    workspace = root / "owner"
    workspace.mkdir(parents=True)
    target = workspace / "existing.txt"
    target.write_text("created concurrently", encoding="utf-8")

    with pytest.raises(patch_engine.PatchConflictError):
        patch_engine._write_workspace_file_at(
            root,
            "owner",
            "existing.txt",
            b"must not overwrite",
            0o644,
            exclusive=True,
        )
    assert target.read_text(encoding="utf-8") == "created concurrently"

    missing_workspace = root / "missing"
    with pytest.raises(patch_engine.WorkspaceNotFoundError):
        patch_engine._write_workspace_file_at(
            root, "missing", "nested/new.txt", b"must not create workspace", 0o644
        )
    assert not missing_workspace.exists()


def test_only_one_patch_can_be_applying_per_workspace(logged_in: Any, database: Any) -> None:
    ana = logged_in("patch-serial@example.com")
    workspace = create_workspace(ana)
    patch_ids: list[str] = []
    for path in ("first.py", "second.py"):
        content = f"value = {len(patch_ids) + 1}\\n"
        response = ana.post(
            f"{BASE}/{workspace['id']}/patches",
            json={
                "summary": f"Añadir {path}",
                "operations": [
                    {
                        "operation": "add",
                        "path": path,
                        "content": content,
                        "content_sha256": sha(content),
                        "base_sha256": None,
                        "reason": "Prueba de serialización",
                    }
                ],
            },
            headers=HEADERS,
        )
        assert response.status_code == 201, response.text
        patch = response.json()
        patch_ids.append(patch["id"])
        approved = ana.post(
            f"{BASE}/{workspace['id']}/patches/{patch['id']}/approve",
            json={"patch_hash": patch["patch_hash"]},
            headers=HEADERS,
        )
        assert approved.status_code == 200, approved.text

    with database.connect() as db:
        db.execute(
            "UPDATE factory_patch_sets SET status = 'applying' WHERE id = ?",
            (patch_ids[0],),
        )
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            db.execute(
                "UPDATE factory_patch_sets SET status = 'applying' WHERE id = ?",
                (patch_ids[1],),
            )


def test_rollback_does_not_delete_a_concurrent_external_add(
    tmp_path: Path,
) -> None:
    root = tmp_path / "workspaces"
    workspace = root / "owner"
    workspace.mkdir(parents=True)
    target = workspace / "race.py"
    target.write_text("external = True\\n", encoding="utf-8")
    backup_dir = tmp_path / "backups" / "patch-1"
    (backup_dir / "files").mkdir(parents=True)
    expected = "patch = True\\n"
    (backup_dir / "manifest.json").write_text(
        '[{"path":"race.py","existed":false,"created_sha256":"' + sha(expected) + '"}]',
        encoding="utf-8",
    )

    patch_engine._restore_backup(root, "owner", backup_dir)
    assert target.read_text(encoding="utf-8") == "external = True\\n"


def test_workspace_rejects_client_selected_filesystem_path(logged_in: Any) -> None:
    ana = logged_in("patch-path-owner@example.com")
    response = ana.post(
        BASE,
        json={"name": "Workspace", "relative_path": "another-users-workspace"},
        headers=HEADERS,
    )
    assert response.status_code == 422


def test_patch_engine_broker_reuses_project_agent_workspace(logged_in: Any) -> None:
    ana = logged_in("patch-project-workspace@example.com")
    project_response = ana.post(
        "/api/projects", json={"name": "Proyecto compartido"}, headers=HEADERS
    )
    assert project_response.status_code == 201, project_response.text
    project = project_response.json()

    provisioned = ana.post(
        f"/api/projects/{project['id']}/workspace",
        headers=HEADERS,
    )
    assert provisioned.status_code == 201, provisioned.text

    created = ana.post(
        BASE,
        json={"name": project["name"], "project_id": project["id"]},
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    workspace = created.json()
    listed = ana.get(BASE)
    assert listed.status_code == 200
    assert any(item["id"] == workspace["id"] for item in listed.json()["workspaces"])

    content = "print('workspace compartido')\\n"
    written = ana.put(
        f"/api/projects/{project['id']}/workspace/file",
        json={"path": "src/main.py", "content": content},
        headers=HEADERS,
    )
    assert written.status_code == 200, written.text
    read = ana.get(
        f"{BASE}/{workspace['id']}/files/content",
        params={"path": "src/main.py"},
    )
    assert read.status_code == 200, read.text
    assert read.json()["content"] == content
