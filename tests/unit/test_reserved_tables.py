"""Contrato de las tablas reservadas de la migración 2 (decisión del propietario, 2026-11-29).

`embeddings`, `agent_runs`, `tasks` y `model_providers` se conservan para su integración futura con
Conocimiento/RAG, ejecución de agentes, Tasks y el AI Router (docs/architecture/reserved-tables.md).
Ningún código las usa todavía. Estos tests fijan lo que esas integraciones darán por hecho:
columnas, claves foráneas compuestas por organización (sin mezcla) y valores permitidos.
Si una migración las cambia, debe hacerlo a propósito y actualizar este contrato.

Enterprise M4 (ADR-EAP-002) cambia `agent_runs` a propósito: siete estados del contrato, agentes
integrados, idempotencia, plazos y versión del agente. Sus reglas nuevas se prueban en
tests/integration/test_agent_run_engine.py y test_agent_runs_api.py; `tasks` no cambia.
"""

import sqlite3
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database

EXPECTED_COLUMNS = {
    "embeddings": [
        "id", "organization_id", "chunk_id", "model", "dimensions", "vector", "created_at",
    ],
    "agent_runs": [
        "id", "organization_id", "agent_id", "agent_version", "builtin_agent", "parent_run_id",
        "triggered_by", "status", "error_kind", "goal_digest", "idempotency_key",
        "autonomy_level", "limits_json", "deadline_at", "request_id", "started_at",
        "finished_at", "created_at", "updated_at",
    ],
    "tasks": [
        "id", "organization_id", "agent_run_id", "title", "status", "due_at",
        "assignee_user_id", "created_by", "created_at",
    ],
    "model_providers": [
        "id", "organization_id", "provider", "model", "enabled", "config_json", "created_at",
    ],
}  # fmt: skip


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    database = Database(tmp_path / "nexaro.db")
    database.ensure_parent()
    migrate(database)
    with database.connect() as connection:
        yield connection


def new_id() -> str:
    return str(uuid.uuid4())


def org(db: sqlite3.Connection, slug: str) -> str:
    org_id = new_id()
    db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, ?, ?)", (org_id, slug, slug))
    return org_id


def org_agent(db: sqlite3.Connection, org_id: str) -> str:
    agent_id = new_id()
    db.execute(
        "INSERT INTO agents (id, organization_id, name) VALUES (?, ?, ?)", (agent_id, org_id, "A")
    )
    return agent_id


@pytest.mark.parametrize("table", sorted(EXPECTED_COLUMNS))
def test_reserved_tables_keep_their_columns(db: sqlite3.Connection, table: str) -> None:
    columns = [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]
    assert columns == EXPECTED_COLUMNS[table]


def test_reserved_tables_are_still_unused_and_empty(db: sqlite3.Connection) -> None:
    """Recién migrada, ninguna tiene filas: ningún arranque ni migración escribe en ellas."""
    for table in EXPECTED_COLUMNS:
        assert db.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"] == 0  # noqa: S608  # nosec B608 - nombre fijo


def test_agent_runs_and_tasks_cannot_cross_organizations(db: sqlite3.Connection) -> None:
    a, b = org(db, "org-a"), org(db, "org-b")
    agent = org_agent(db, a)
    run = new_id()
    db.execute(
        "INSERT INTO agent_runs (id, organization_id, agent_id) VALUES (?, ?, ?)", (run, a, agent)
    )
    assert db.execute("SELECT status FROM agent_runs").fetchone()["status"] == "pending"
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO agent_runs (id, organization_id, agent_id) VALUES (?, ?, ?)",
            (new_id(), b, agent),
        )
    db.execute(
        "INSERT INTO tasks (id, organization_id, agent_run_id, title) VALUES (?, ?, ?, ?)",
        (new_id(), a, run, "Revisar informe"),
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO tasks (id, organization_id, agent_run_id, title) VALUES (?, ?, ?, ?)",
            (new_id(), b, run, "Ajena"),
        )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "UPDATE agent_runs SET status = 'paused' WHERE id = ?", (run,)
        )  # estados cerrados: los siete de contracts.TaskStatus (M4)


def test_embeddings_follow_their_chunk_and_organization(db: sqlite3.Connection) -> None:
    a, b = org(db, "org-a"), org(db, "org-b")
    document, chunk = new_id(), new_id()
    db.execute(
        "INSERT INTO documents (id, organization_id, title) VALUES (?, ?, ?)", (document, a, "Doc")
    )
    db.execute(
        "INSERT INTO document_chunks (id, organization_id, document_id, ordinal, content)"
        " VALUES (?, ?, ?, 0, 'texto')",
        (chunk, a, document),
    )
    insert = (
        "INSERT INTO embeddings (id, organization_id, chunk_id, model, dimensions, vector)"
        " VALUES (?, ?, ?, 'nomic-embed-text', 3, ?)"
    )
    db.execute(insert, (new_id(), a, chunk, b"\x00" * 12))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert, (new_id(), b, chunk, b"\x00" * 12))  # otra organización
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert, (new_id(), a, chunk, b"\x00" * 12))  # un vector por (chunk, modelo)
    db.execute("DELETE FROM documents WHERE id = ?", (document,))
    assert db.execute("SELECT COUNT(*) AS n FROM embeddings").fetchone()["n"] == 0, "en cascada"


def test_model_providers_only_accept_known_providers_per_organization(
    db: sqlite3.Connection,
) -> None:
    a = org(db, "org-a")
    insert = (
        "INSERT INTO model_providers (id, organization_id, provider, model) VALUES (?, ?, ?, ?)"
    )
    provider = new_id()
    db.execute(insert, (provider, a, "ollama", "qwen2.5:3b"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert, (new_id(), a, "ollama", "qwen2.5:3b"))  # repetido en la organización
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(insert, (new_id(), a, "openai", "gpt"))  # proveedor no registrado
    agent = org_agent(db, a)
    db.execute("UPDATE agents SET model_provider_id = ? WHERE id = ?", (provider, agent))
