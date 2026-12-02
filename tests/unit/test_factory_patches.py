"""Validación estructural de PatchSets: no hay acceso al filesystem ni ejecución."""

import pytest

from products.factory.patches import PatchSetValidationError, validate_patchset


def _add(path: str, content: str) -> dict[str, str]:
    return {"operation": "add", "path": path, "content": content}


def test_patchset_hash_is_stable_and_covers_content() -> None:
    first = validate_patchset("task-1", [_add("src/main.py", "print(1)")])
    reordered = validate_patchset("task-1", [_add("src/main.py", "print(1)")])
    changed = validate_patchset("task-1", [_add("src/main.py", "print(2)")])
    assert first["sha256"] == reordered["sha256"]
    assert first["sha256"] != changed["sha256"]


def test_patchset_hash_is_bound_to_owner_and_project() -> None:
    operations = [_add("src/main.py", "print(1)")]
    first = validate_patchset(
        "task-1", operations, owner_user_id="owner-a", project_id="project-a"
    )
    other_project = validate_patchset(
        "task-1", operations, owner_user_id="owner-a", project_id="project-b"
    )
    other_owner = validate_patchset(
        "task-1", operations, owner_user_id="owner-b", project_id="project-a"
    )
    assert first["sha256"] != other_project["sha256"]
    assert first["sha256"] != other_owner["sha256"]


@pytest.mark.parametrize(
    "path",
    [
        "../outside.txt",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "src\\main.py",
        ".git/config",
        "src/.env",
        "src/.env.staging",
        "secrets/token.txt",
        "keys/private.pem",
        "src/CON.txt",
        "src//main.py",
        "src/./main.py",
    ],
)
def test_patchset_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [_add(path, "x")])


def test_modify_and_delete_require_expected_base_hash() -> None:
    for operation in ("modify", "delete"):
        item: dict[str, str | None] = {"operation": operation, "path": "src/a.py"}
        if operation == "modify":
            item["content"] = "x"
        with pytest.raises(PatchSetValidationError):
            validate_patchset("task-1", [item])


def test_add_rejects_unexpected_base_hash() -> None:
    item = {**_add("src/a.py", "x"), "expected_sha256": "a" * 64}
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [item])


def test_delete_rejects_content_and_text_rejects_nul() -> None:
    delete = {
        "operation": "delete",
        "path": "src/a.py",
        "expected_sha256": "a" * 64,
        "content": "",
    }
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [delete])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [_add("src/a.py", "a\x00b")])


def test_duplicate_paths_are_case_insensitive() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset(
            "task-1",
            [_add("src/Main.py", "a"), _add("src/main.py", "b")],
        )


def test_patchset_enforces_operation_and_payload_limits() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [_add("a.py", "x" * 100_001)])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "run", "path": "a.py", "content": "x"}])
