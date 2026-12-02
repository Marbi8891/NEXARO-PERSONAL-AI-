"""Agent Runtime: journal, allowlist y verificación basada en evidencia."""

import sqlite3
from pathlib import Path

from products.agent_runtime.execution import (
    OperationStatus,
    ToolExecutionEngine,
    ToolRequest,
    execute_and_record,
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
    traversal = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "read", "../outside-agent-runtime.txt"), engine
    )
    symlink = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "read", "link.txt"), engine
    )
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


def test_interrupted_running_operations_are_marked_failed(tmp_path: Path) -> None:
    db = _db()
    db.execute(
        "INSERT INTO agent_operations("
        "id,owner_user_id,tool,parameters_json,status,created_at,started_at) "
        "VALUES('op-1','user-1','testing','{}','RUNNING','2026-12-02T10:00:00+00:00',"
        "'2026-12-02T10:00:01+00:00')"
    )
    recovered = recover_interrupted_operations(db)
    row = db.execute(
        "SELECT status,evidence_json,finished_at FROM agent_operations WHERE id='op-1'"
    ).fetchone()
    assert recovered == 1
    assert row["status"] == "FAILED"
    assert "interrupted_on_restart" in row["evidence_json"]
    assert row["finished_at"]


def test_operation_cannot_be_read_through_another_owner(tmp_path: Path) -> None:
    from products.agent_runtime.execution import get_operation

    db = _db()
    operation = execute_and_record(
        db, "user-1", ToolRequest("filesystem", "list", "."), ToolExecutionEngine(tmp_path),
    )
    assert get_operation(db, "different-user", operation.id) is None
