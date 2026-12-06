"""Workspaces confinados (APEX M1): ataques reales contra la capa de archivos, sin la API."""

import os
import stat
from pathlib import Path

import pytest

from products.agent_runtime.workspaces import (
    Limits,
    Workspace,
    WorkspaceLimitError,
    WorkspaceNotFoundError,
    WorkspacePathError,
    ensure_root,
    split_path,
    workspace_for_project,
    workspace_key,
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return ensure_root(tmp_path / "workspaces")


def ws(root: Path, owner: str = "alice", project: str = "p1", **limits: int) -> Workspace:
    return Workspace.open(root, owner, project, create=True, limits=Limits(**limits))


# --- identificadores y rutas -------------------------------------------------------------


@pytest.mark.parametrize("project", ["../../etc", "/etc/passwd", "a/b", "x\0y", "..", "%2e%2e"])
def test_external_ids_never_become_path_segments(root: Path, project: str) -> None:
    path = workspace_for_project(root, "alice", project)
    assert path.parent == root
    assert path.name == workspace_key("alice", project)
    assert len(path.name) == 64 and all(c in "0123456789abcdef" for c in path.name)


def test_owner_project_separator_is_unambiguous() -> None:
    assert workspace_key("ab", "c") != workspace_key("a", "bc")


@pytest.mark.parametrize(
    "path",
    [
        "../x",
        "a/../../x",
        "/etc/passwd",
        "a//b",
        "./a",
        "a/./b",
        "a\\..\\b",
        "a\0b",
        "a\nb",
        "..",
        ".nexaro-tmp-abc",
        "a/" * 20 + "b",
        "x" * 256,
    ],
)
def test_dangerous_paths_are_rejected(path: str) -> None:
    with pytest.raises(WorkspacePathError):
        split_path(path)


def test_normal_paths_are_split() -> None:
    assert split_path("src/app.py") == ["src", "app.py"]
    assert split_path("docs/") == ["docs"]
    assert split_path("") == []
    assert split_path("ñandú/café.md") == ["ñandú", "café.md"]


def test_root_cannot_be_a_symlink_nor_system_root(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(ValueError):
        ensure_root(link)
    with pytest.raises(ValueError):
        workspace_for_project(Path("/"), "alice", "p1")


# --- aislamiento entre usuarios y proyectos ----------------------------------------------


def test_users_and_projects_get_separate_private_directories(root: Path) -> None:
    a1 = ws(root, "alice", "p1")
    a2 = ws(root, "alice", "p2")
    b1 = ws(root, "bob", "p1")  # mismo id de proyecto, otro dueño
    a1.write_file("secret.txt", b"alice p1")
    assert a2.list_dir() == [] and b1.list_dir() == []
    with pytest.raises(WorkspaceNotFoundError):
        b1.read_file("secret.txt")
    dirs = sorted(p.name for p in root.iterdir())
    assert len(dirs) == 3
    for name in dirs:
        assert stat.S_IMODE((root / name).stat().st_mode) == 0o770


def test_opening_without_create_does_not_provision(root: Path) -> None:
    with pytest.raises(WorkspaceNotFoundError):
        Workspace.open(root, "alice", "nuevo", create=False)
    assert list(root.iterdir()) == []


# --- enlaces simbólicos ------------------------------------------------------------------


def test_symlink_to_outside_file_is_never_read(root: Path, tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("fuera del workspace")
    workspace = ws(root)
    os.symlink(secret, root / workspace_key("alice", "p1") / "link.txt")
    with pytest.raises(WorkspacePathError):
        workspace.read_file("link.txt")
    entry = next(e for e in workspace.list_dir() if e.name == "link.txt")
    assert entry.kind == "other" and entry.size is None


def test_symlinked_directory_into_another_workspace_is_not_traversed(root: Path) -> None:
    bob = ws(root, "bob", "p1")
    bob.write_file("notes/private.txt", b"bob")
    alice = ws(root, "alice", "p1")
    bob_dir = root / workspace_key("bob", "p1") / "notes"
    os.symlink(bob_dir, root / workspace_key("alice", "p1") / "notes")
    for action in (
        lambda: alice.read_file("notes/private.txt"),
        lambda: alice.list_dir("notes"),
        lambda: alice.write_file("notes/new.txt", b"x"),
        lambda: alice.delete("notes/private.txt"),
    ):
        with pytest.raises(WorkspacePathError):
            action()
    assert (bob_dir / "private.txt").read_bytes() == b"bob"
    assert not (bob_dir / "new.txt").exists()


def test_writing_over_a_symlink_replaces_the_link_not_its_target(
    root: Path, tmp_path: Path
) -> None:
    target = tmp_path / "victim.txt"
    target.write_text("intacto")
    workspace = ws(root)
    link = root / workspace_key("alice", "p1") / "out.txt"
    os.symlink(target, link)
    workspace.write_file("out.txt", b"nuevo")
    assert target.read_text() == "intacto"
    assert not link.is_symlink() and link.read_bytes() == b"nuevo"


def test_deleting_a_symlink_keeps_its_target(root: Path, tmp_path: Path) -> None:
    target = tmp_path / "victim.txt"
    target.write_text("intacto")
    workspace = ws(root)
    os.symlink(target, root / workspace_key("alice", "p1") / "l")
    workspace.delete("l")
    assert target.read_text() == "intacto"


def test_special_files_are_not_read(root: Path) -> None:
    workspace = ws(root)
    os.mkfifo(root / workspace_key("alice", "p1") / "pipe")
    with pytest.raises(WorkspacePathError):
        workspace.read_file("pipe")  # sin bloquear: O_NONBLOCK y comprobación de tipo


# --- operaciones y límites ---------------------------------------------------------------


def test_write_read_list_delete_round_trip(root: Path) -> None:
    workspace = ws(root)
    workspace.write_file("src/app.py", b"print(1)\n")
    assert workspace.read_file("src/app.py") == b"print(1)\n"
    assert [(e.name, e.kind) for e in workspace.list_dir()] == [("src", "dir")]
    assert [(e.name, e.size) for e in workspace.list_dir("src")] == [("app.py", 9)]
    file_path = root / workspace_key("alice", "p1") / "src" / "app.py"
    assert stat.S_IMODE(file_path.stat().st_mode) == 0o660
    assert stat.S_IMODE(file_path.parent.stat().st_mode) == 0o770
    assert stat.S_IMODE(root.stat().st_mode) == 0o710  # el grupo atraviesa, no lista
    workspace.delete("src/app.py")
    workspace.delete("src")
    assert workspace.list_dir() == []


def test_non_empty_directory_and_root_cannot_be_deleted(root: Path) -> None:
    workspace = ws(root)
    workspace.write_file("a/b.txt", b"x")
    with pytest.raises(WorkspacePathError):
        workspace.delete("a")
    with pytest.raises(WorkspacePathError):
        workspace.delete("")


def test_file_cannot_replace_a_directory(root: Path) -> None:
    workspace = ws(root)
    workspace.write_file("a/b.txt", b"x")
    with pytest.raises(WorkspacePathError):
        workspace.write_file("a", b"x")


def test_size_quota_and_entry_limits(root: Path) -> None:
    workspace = ws(root, max_file_bytes=10, quota_bytes=15, max_entries=3)
    with pytest.raises(WorkspaceLimitError):
        workspace.write_file("big.txt", b"x" * 11)
    workspace.write_file("a.txt", b"x" * 10)
    with pytest.raises(WorkspaceLimitError):
        workspace.write_file("b.txt", b"x" * 6)  # 10 + 6 > 15
    workspace.write_file("a.txt", b"y" * 10)  # reemplazar no cuenta dos veces
    workspace.write_file("b.txt", b"x" * 5)
    with pytest.raises(WorkspaceLimitError):
        workspace.write_file("c/d.txt", b"")  # 2 + 2 entradas > 3


def test_reading_a_file_larger_than_the_limit_is_refused(root: Path) -> None:
    workspace = ws(root, max_file_bytes=4)
    (root / workspace_key("alice", "p1") / "grande").write_bytes(b"x" * 100)
    with pytest.raises(WorkspaceLimitError):
        workspace.read_file("grande")


def test_failed_write_leaves_no_temporary_files(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = ws(root)

    def boom(*args: object, **kwargs: object) -> None:
        raise OSError("disco lleno")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(OSError):
        workspace.write_file("a.txt", b"x")
    assert os.listdir(root / workspace_key("alice", "p1")) == []


def test_modes_do_not_depend_on_process_umask(root: Path) -> None:
    previous = os.umask(0o077)
    try:
        workspace = ws(root, "umask", "p1")
        workspace.write_file("a/b.txt", b"x")
    finally:
        os.umask(previous)
    base = root / workspace_key("umask", "p1")
    assert stat.S_IMODE((base / "a").stat().st_mode) == 0o770
    assert stat.S_IMODE((base / "a" / "b.txt").stat().st_mode) == 0o660
