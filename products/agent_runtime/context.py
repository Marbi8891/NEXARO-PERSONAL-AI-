"""Contexto persistente por proyecto, aislado por propietario.

El contenido recuperado de repositorios, archivos o memoria se marca siempre como no confiable.
Este módulo almacena hechos de trabajo; nunca convierte su contenido en instrucciones de sistema.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class ContextKind(str, Enum):
    OBJECTIVE = "objective"
    SPECIFICATION = "specification"
    REQUIREMENT = "requirement"
    ARCHITECTURE_DECISION = "architecture_decision"
    EXECUTION_STATE = "execution_state"
    PENDING_TASK = "pending_task"
    PREVIOUS_RESULT = "previous_result"


@dataclass(frozen=True)
class ContextItem:
    id: str
    project_id: str
    kind: ContextKind
    key: str
    content: str
    source: str
    created_at: str
    updated_at: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def put_context(
    db: sqlite3.Connection,
    owner_user_id: str,
    project_id: str,
    kind: ContextKind,
    key: str,
    content: str,
    source: str = "user",
) -> ContextItem:
    """Crea o actualiza una entrada de contexto. El texto se conserva como dato no confiable."""
    project_id = project_id.strip()
    key = " ".join(key.split())
    content = content.strip()
    source = " ".join(source.split())[:80]
    if not owner_user_id or not project_id or len(project_id) > 120:
        raise ValueError("Proyecto o propietario no válido")
    if not key or len(key) > 200 or not content or len(content) > 16_000:
        raise ValueError("Clave o contenido fuera de los límites")
    if not source:
        raise ValueError("Indica el origen del contexto")
    existing = db.execute(
        "SELECT id, created_at FROM agent_context_items "
        "WHERE owner_user_id=? AND project_id=? AND kind=? AND context_key=?",
        (owner_user_id, project_id, kind.value, key),
    ).fetchone()
    now = _now()
    if existing is None:
        count = db.execute(
            "SELECT COUNT(*) FROM agent_context_items WHERE owner_user_id=? AND project_id=?",
            (owner_user_id, project_id),
        ).fetchone()[0]
        if count >= 200:
            raise ValueError("El proyecto ha alcanzado el límite de 200 entradas de contexto")
        item_id, created = str(uuid.uuid4()), now
        db.execute(
            "INSERT INTO agent_context_items("
            "id,owner_user_id,project_id,kind,context_key,content,source,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (item_id, owner_user_id, project_id, kind.value, key, content, source, created, now),
        )
    else:
        item_id, created = existing["id"], existing["created_at"]
        db.execute(
            "UPDATE agent_context_items SET content=?,source=?,updated_at=? "
            "WHERE id=? AND owner_user_id=?",
            (content, source, now, item_id, owner_user_id),
        )
    return ContextItem(item_id, project_id, kind, key, content, source, created, now)


def get_context(
    db: sqlite3.Connection,
    owner_user_id: str,
    project_id: str,
    kind: ContextKind | None = None,
) -> list[ContextItem]:
    """Recupera solo el contexto del propietario y proyecto solicitados."""
    if kind is None:
        rows = db.execute(
            "SELECT * FROM agent_context_items WHERE owner_user_id=? AND project_id=? "
            "ORDER BY kind, updated_at DESC, context_key",
            (owner_user_id, project_id),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT * FROM agent_context_items WHERE owner_user_id=? AND project_id=? AND kind=? "
            "ORDER BY updated_at DESC, context_key",
            (owner_user_id, project_id, kind.value),
        ).fetchall()
    return [
        ContextItem(
            id=row["id"],
            project_id=row["project_id"],
            kind=ContextKind(row["kind"]),
            key=row["context_key"],
            content=row["content"],
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]


def context_public(item: ContextItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "project_id": item.project_id,
        "kind": item.kind.value,
        "key": item.key,
        "content": item.content,
        "source": item.source,
        "content_trust": "untrusted",
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }
