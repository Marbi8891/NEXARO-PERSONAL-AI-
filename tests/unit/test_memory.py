import sqlite3
from pathlib import Path

import pytest

from nexaro_core.database import platform_migrations
from nexaro_core.memory import (
    MemoryNotFoundError,
    MemoryValidationError,
    create_memory,
    delete_memory,
    expire_memories,
    get_memory,
    list_memories,
    update_memory,
)

MIGRATION = (
    Path(__file__).parents[2]
    / "packages"
    / "nexaro_core"
    / "database"
    / "migrations"
    / "sqlite"
    / "0024_memory_core.sql"
)


@pytest.fixture
def db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE users (id TEXT PRIMARY KEY);
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            organization_id TEXT
        );
        INSERT INTO users (id) VALUES ('user-a'), ('user-b');
        INSERT INTO projects (id, owner_user_id) VALUES ('project-a', 'user-a');
        INSERT INTO conversations (id, user_id) VALUES ('conversation-a', 'user-a');
        INSERT INTO conversations (id, user_id, organization_id)
            VALUES ('api-conversation-b', 'user-b', 'org-b');
        """
    )
    connection.executescript(MIGRATION.read_text(encoding="utf-8"))
    try:
        yield connection
    finally:
        connection.close()


def test_create_and_get_explicit_memory(db: sqlite3.Connection) -> None:
    created = create_memory(db, "user-a", "Prefiere respuestas breves", memory_type="procedural")

    loaded = get_memory(db, "user-a", created["id"])

    assert loaded["content"] == "Prefiere respuestas breves"
    assert loaded["memory_type"] == "procedural"
    assert loaded["status"] == "active"
    assert loaded["confidence"] == 1.0


def test_memories_are_isolated_by_owner(db: sqlite3.Connection) -> None:
    created = create_memory(db, "user-a", "Dato privado", memory_type="semantic")

    with pytest.raises(MemoryNotFoundError):
        get_memory(db, "user-b", created["id"])

    assert list_memories(db, "user-b") == []


def test_project_memories_are_separate_from_personal_memories(
    db: sqlite3.Connection,
) -> None:
    personal = create_memory(db, "user-a", "Personal", memory_type="episodic")
    project = create_memory(
        db,
        "user-a",
        "Decisión del proyecto",
        memory_type="contextual",
        project_id="project-a",
    )

    assert [item["id"] for item in list_memories(db, "user-a")] == [personal["id"]]
    assert [item["id"] for item in list_memories(db, "user-a", project_id="project-a")] == [
        project["id"]
    ]


def test_foreign_project_is_rejected(db: sqlite3.Connection) -> None:
    with pytest.raises(MemoryNotFoundError):
        create_memory(
            db,
            "user-b",
            "No autorizado",
            memory_type="contextual",
            project_id="project-a",
        )


def test_foreign_source_conversation_is_rejected(db: sqlite3.Connection) -> None:
    with pytest.raises(MemoryNotFoundError):
        create_memory(
            db,
            "user-b",
            "No autorizado",
            memory_type="episodic",
            source_conversation_id="conversation-a",
        )


@pytest.mark.parametrize(
    ("content", "memory_type", "confidence", "expires_at"),
    [
        (" ", "semantic", 1.0, None),
        ("válido", "unknown", 1.0, None),
        ("válido", "semantic", 1.1, None),
        ("válido", "semantic", True, None),
        ("válido", "semantic", 1.0, -1),
    ],
)
def test_invalid_memory_data_is_rejected(
    db: sqlite3.Connection,
    content: str,
    memory_type: str,
    confidence: float,
    expires_at: int | None,
) -> None:
    with pytest.raises(MemoryValidationError):
        create_memory(
            db,
            "user-a",
            content,
            memory_type=memory_type,
            confidence=confidence,
            expires_at=expires_at,
        )


def test_update_and_delete_are_owner_scoped(db: sqlite3.Connection) -> None:
    created = create_memory(db, "user-a", "Original", memory_type="semantic")

    with pytest.raises(MemoryNotFoundError):
        update_memory(db, "user-b", created["id"], content="Intrusión")

    updated = update_memory(db, "user-a", created["id"], content="Corregido", status="archived")
    assert updated["content"] == "Corregido"
    assert updated["status"] == "archived"

    with pytest.raises(MemoryNotFoundError):
        delete_memory(db, "user-b", created["id"])

    delete_memory(db, "user-a", created["id"])
    with pytest.raises(MemoryNotFoundError):
        get_memory(db, "user-a", created["id"])


def test_expiration_archives_only_the_owners_expired_memories(
    db: sqlite3.Connection,
) -> None:
    expired = create_memory(db, "user-a", "Temporal", memory_type="contextual", expires_at=100)
    active = create_memory(db, "user-a", "Persistente", memory_type="semantic")
    other = create_memory(db, "user-b", "Otro usuario", memory_type="semantic", expires_at=100)

    assert expire_memories(db, "user-a", now=100) == 1
    assert get_memory(db, "user-a", expired["id"])["status"] == "archived"
    assert get_memory(db, "user-a", active["id"])["status"] == "active"
    assert get_memory(db, "user-b", other["id"])["status"] == "active"


def test_list_limit_is_bounded(db: sqlite3.Connection) -> None:
    with pytest.raises(MemoryValidationError):
        list_memories(db, "user-a", limit=101)


def test_platform_migrations_register_memory_core_as_version_24() -> None:
    migrations = platform_migrations()
    assert migrations[-2].version == 24
    assert migrations[-2].name == "memory_core"
    assert migrations[-1].version == 25
    assert migrations[-1].name == "conversation_memory_consent"


def test_organization_api_conversation_cannot_be_memory_provenance(
    db: sqlite3.Connection,
) -> None:
    with pytest.raises(MemoryNotFoundError):
        create_memory(
            db,
            "user-b",
            "No mezclar ámbitos",
            memory_type="episodic",
            source_conversation_id="api-conversation-b",
        )


def test_database_rejects_changing_memory_owner(db: sqlite3.Connection) -> None:
    created = create_memory(db, "user-a", "Propietario inmutable", memory_type="semantic")

    with pytest.raises(sqlite3.IntegrityError, match="propietario"):
        db.execute("UPDATE memory_items SET user_id = 'user-b' WHERE id = ?", (created["id"],))
