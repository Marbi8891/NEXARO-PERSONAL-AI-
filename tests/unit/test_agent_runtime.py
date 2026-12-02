"""Agent Runtime: journal, allowlist y verificación basada en evidencia."""

import sqlite3
from pathlib import Path

from products.agent_runtime.execution import (
    OperationStatus, ToolExecutionEngine, ToolRequest, execute_and_record, init_schema,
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
    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "read", "README.md"),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.VERIFIED
    assert operation.result["output"] == "hello"
    assert operation.evidence[0]["kind"] == "file_read"
    assert operation.id


def test_path_traversal_and_symlinks_are_rejected(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-agent-runtime.txt"
    outside.write_text("secret", encoding="utf-8")
    (tmp_path / "link.txt").symlink_to(outside)
    db = _db()
    engine = ToolExecutionEngine(tmp_path)
    traversal = execute_and_record(db, "user-1", ToolRequest("filesystem", "read", "../outside-agent-runtime.txt"), engine)
    symlink = execute_and_record(db, "user-1", ToolRequest("filesystem", "read", "link.txt"), engine)
    assert traversal.status == OperationStatus.FAILED
    assert symlink.status == OperationStatus.FAILED
    outside.unlink()


def test_pytest_requires_explicit_approval(tmp_path: Path) -> None:
    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("testing", "pytest", approved=False),
        ToolExecutionEngine(tmp_path),
    )
    assert operation.status == OperationStatus.BLOCKED
    assert operation.exit_code is None


def test_unconfigured_integrations_are_blocked_not_simulated(tmp_path: Path) -> None:
    db = _db()
    for tool, action in (("github", "create_pr"), ("docker", "ps"), ("terminal", "run")):
        operation = execute_and_record(
            db, "user-1", ToolRequest(tool, action), ToolExecutionEngine(tmp_path),
        )
        assert operation.status == OperationStatus.BLOCKED
        assert operation.evidence[0]["kind"] == "tool_not_configured"


def test_operation_is_persisted_with_owner_and_timestamps(tmp_path: Path) -> None:
    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("git", "status"), ToolExecutionEngine(tmp_path),
    )
    row = db.execute("SELECT * FROM agent_operations WHERE id=?", (operation.id,)).fetchone()
    assert row["owner_user_id"] == "user-1"
    assert row["status"] in {"VERIFIED", "FAILED"}
    assert row["created_at"] and row["started_at"] and row["finished_at"]
