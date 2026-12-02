"""Agent Runtime: journal, allowlist y verificación basada en evidencia."""

import sqlite3

import pytest
from pathlib import Path

from products.agent_runtime.execution import (
    OperationStatus,
    ToolExecutionEngine,
    ToolRequest,
    execute_and_record,
    get_operation,
    init_schema,
    recover_interrupted_operations,
)


def _db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE users(id TEXT PRIMARY KEY)")
    db.execute("INSERT INTO users VALUES('user-1')")
    init_schema(db)
    return db


def test_filesystem_read_is_executed_and_verified(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("hello", encoding="utf-8")
    operation = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("filesystem", "read", "README.md"),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.VERIFIED
    assert operation.result["output"] == "hello"
    assert operation.result["content_trust"] == "untrusted"
    assert operation.evidence[0]["kind"] == "file_read"
    assert operation.id


def test_path_traversal_and_symlinks_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-agent-runtime.txt"
    outside.write_text("secret", encoding="utf-8")
    (tmp_path / "link.txt").symlink_to(outside)
    engine = ToolExecutionEngine(tmp_path)
    traversal = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("filesystem", "read", "../outside-agent-runtime.txt"),
        engine,
    )
    symlink = execute_and_record(
        _db(), "user-1", ToolRequest("filesystem", "read", "link.txt"), engine
    )
    assert traversal.status == OperationStatus.FAILED
    assert symlink.status == OperationStatus.FAILED
    outside.unlink()


def test_sensitive_paths_are_blocked(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("API_KEY=not-for-agents", encoding="utf-8")
    operation = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("filesystem", "read", ".env"),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.FAILED
    assert "not-for-agents" not in str(operation.result)


def test_secrets_are_redacted_before_persistence(tmp_path: Path) -> None:
    (tmp_path / "config.txt").write_text(
        "API_KEY=not-for-agents\nAuthorization: Bearer abc.def.ghi",
        encoding="utf-8",
    )
    operation = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("filesystem", "read", "config.txt"),
        ToolExecutionEngine(tmp_path),
    )
    output = operation.result["output"]
    assert operation.status == OperationStatus.VERIFIED
    assert "not-for-agents" not in output
    assert "abc.def.ghi" not in output
    assert "[REDACTED]" in output


def test_pytest_requires_explicit_approval(tmp_path: Path) -> None:
    operation = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("testing", "pytest", approved=False),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.BLOCKED
    assert operation.exit_code is None

def test_pytest_remains_blocked_even_after_approval_without_sandbox(tmp_path: Path) -> None:
    operation = execute_and_record(
        _db(),
        "user-1",
        ToolRequest("testing", "pytest", approved=True),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.BLOCKED
    assert operation.evidence[0]["kind"] == "sandbox_not_configured"


def test_unconfigured_integrations_are_blocked_not_simulated(tmp_path: Path) -> None:
    for tool, action in (("github", "create_pr"), ("docker", "ps"), ("terminal", "run")):
        operation = execute_and_record(
            _db(), "user-1", ToolRequest(tool, action), ToolExecutionEngine(tmp_path)
        )
        assert operation.status == OperationStatus.BLOCKED
        assert operation.evidence[0]["kind"] == "tool_not_configured"


def test_operation_is_persisted_with_owner_and_timestamps(tmp_path: Path) -> None:
    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("git", "status"), ToolExecutionEngine(tmp_path)
    )
    row = db.execute("SELECT * FROM agent_operations WHERE id=?", (operation.id,)).fetchone()
    assert row["owner_user_id"] == "user-1"
    assert row["status"] in {"VERIFIED", "FAILED"}
    assert row["created_at"] and row["started_at"] and row["finished_at"]


def test_interrupted_planned_and_running_operations_are_marked_failed() -> None:
    db = _db()
    db.executemany(
        "INSERT INTO agent_operations("
        "id,owner_user_id,tool,parameters_json,status,created_at) VALUES(?,?,?,?,?,?)",
        [
            ("op-planned", "user-1", "testing", "{}", "PLANNED", "2026-12-02T10:00:00+00:00"),
            ("op-running", "user-1", "testing", "{}", "RUNNING", "2026-12-02T10:00:00+00:00"),
        ],
    )
    recovered = recover_interrupted_operations(db)
    rows = db.execute(
        "SELECT status,evidence_json,finished_at FROM agent_operations ORDER BY id"
    ).fetchall()
    assert recovered == 2
    assert all(row["status"] == "FAILED" for row in rows)
    assert all("interrupted_on_restart" in row["evidence_json"] for row in rows)
    assert all(row["finished_at"] for row in rows)


def test_operation_cannot_be_read_through_another_owner(tmp_path: Path) -> None:
    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "list", "."), ToolExecutionEngine(tmp_path)
    )
    assert get_operation(db, "different-user", operation.id) is None


def test_only_one_running_operation_per_user(tmp_path: Path) -> None:
    db = _db()
    db.execute(
        "INSERT INTO agent_operations("
        "id,owner_user_id,tool,parameters_json,status,created_at) "
        "VALUES('already-running','user-1','testing','{}','RUNNING','2026-12-02T10:00:00+00:00')"
    )
    operation = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "list", "."), ToolExecutionEngine(tmp_path)
    )
    assert operation.status == OperationStatus.BLOCKED
    assert operation.evidence[0]["kind"] == "concurrency_limit"

def test_repository_metadata_and_env_variants_are_blocked(tmp_path: Path) -> None:
    git_dir = tmp_path / ".git"
    git_dir.mkdir()
    (git_dir / "config").write_text("credential helper config", encoding="utf-8")
    (tmp_path / ".env.production").write_text("SECRET=private", encoding="utf-8")
    engine = ToolExecutionEngine(tmp_path)
    for path in (".git/config", ".env.production"):
        operation = execute_and_record(
            _db(), "user-1", ToolRequest("filesystem", "read", path), engine
        )
        assert operation.status == OperationStatus.FAILED


def test_filesystem_root_cannot_be_used_as_workspace() -> None:
    with pytest.raises(ValueError, match="raíz del sistema"):
        ToolExecutionEngine(Path("/"))
