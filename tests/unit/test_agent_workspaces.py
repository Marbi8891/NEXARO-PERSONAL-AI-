"""Pruebas de aislamiento y creación segura de workspaces."""

import hashlib
import os
import stat
from pathlib import Path

import pytest

from products.agent_runtime.workspaces import workspace_for_project


pytestmark = pytest.mark.security


def test_workspace_is_stable_for_same_owner_and_project(tmp_path: Path) -> None:
    first = workspace_for_project(tmp_path, "user-1", "project-1")
    second = workspace_for_project(tmp_path, "user-1", "project-1")

    assert first == second
    assert first.is_dir()
    assert stat.S_IMODE(first.stat().st_mode) == 0o700


def test_users_and_projects_receive_distinct_workspaces(tmp_path: Path) -> None:
    user_a = workspace_for_project(tmp_path, "user-a", "project-1")
    user_b = workspace_for_project(tmp_path, "user-b", "project-1")
    project_b = workspace_for_project(tmp_path, "user-a", "project-2")

    assert len({user_a, user_b, project_b}) == 3


@pytest.mark.parametrize(
    ("owner", "project"),
    [("", "project"), ("user", ""), ("  ", "project"), ("user", " " * 2)],
)
def test_empty_identifiers_are_rejected(tmp_path: Path, owner: str, project: str) -> None:
    with pytest.raises(ValueError):
        workspace_for_project(tmp_path, owner, project)


def test_overlong_identifiers_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        workspace_for_project(tmp_path, "u" * 201, "project")


def test_symlink_at_workspace_location_is_rejected(tmp_path: Path) -> None:
    if not getattr(os, "O_NOFOLLOW", 0) or not getattr(os, "O_DIRECTORY", 0):
        pytest.skip("La plataforma no soporta apertura segura de directorios")

    owner, project = "user-a", "project-a"
    key = hashlib.sha256(f"{owner}\0{project}".encode("utf-8")).hexdigest()
    target = tmp_path / "other-user"
    target.mkdir()
    (tmp_path / key).symlink_to(target, target_is_directory=True)

    with pytest.raises(OSError):
        workspace_for_project(tmp_path, owner, project)


def test_workspace_root_must_exist(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        workspace_for_project(tmp_path / "missing", "user", "project")


def test_system_root_is_rejected() -> None:
    with pytest.raises(ValueError):
        workspace_for_project(Path("/"), "user", "project")
