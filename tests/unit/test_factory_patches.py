"""Validación estructural de PatchSets: no hay acceso al filesystem ni ejecución."""
import pytest

from products.factory.patches import PatchSetValidationError, validate_patchset


def test_patchset_hash_is_stable_and_covers_content() -> None:
    first = validate_patchset("task-1", [{"operation": "add", "path": "src/main.py", "content": "print(1)"}])
    reordered = validate_patchset("task-1", [{"operation": "add", "path": "src/main.py", "content": "print(1)"}])
    changed = validate_patchset("task-1", [{"operation": "add", "path": "src/main.py", "content": "print(2)"}])
    assert first["sha256"] == reordered["sha256"]
    assert first["sha256"] != changed["sha256"]


@pytest.mark.parametrize(
    "path",
    [
        "../outside.txt", "/etc/passwd", "C:/Windows/win.ini", "src\\main.py",
        ".git/config", "src/.env", "src/.env.staging", "secrets/token.txt",
        "keys/private.pem", "src/CON.txt", "src//main.py", "src/./main.py",
    ],
)
def test_patchset_rejects_unsafe_paths(path: str) -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "add", "path": path, "content": "x"}])


def test_modify_and_delete_require_expected_base_hash() -> None:
    for operation in ("modify", "delete"):
        with pytest.raises(PatchSetValidationError):
            validate_patchset("task-1", [{"operation": operation, "path": "src/a.py", "content": None if operation == "delete" else "x"}])


def test_add_rejects_unexpected_base_hash() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "add", "path": "src/a.py", "content": "x", "expected_sha256": "a" * 64}])


def test_delete_rejects_content_and_text_rejects_nul() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "delete", "path": "src/a.py", "expected_sha256": "a" * 64, "content": ""}])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "add", "path": "src/a.py", "content": "a\\x00b"}])


def test_duplicate_paths_are_case_insensitive() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [
            {"operation": "add", "path": "src/Main.py", "content": "a"},
            {"operation": "add", "path": "src/main.py", "content": "b"},
        ])


def test_patchset_enforces_operation_and_payload_limits() -> None:
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "add", "path": "a.py", "content": "x" * 100_001}])
    with pytest.raises(PatchSetValidationError):
        validate_patchset("task-1", [{"operation": "run", "path": "a.py", "content": "x"}])
