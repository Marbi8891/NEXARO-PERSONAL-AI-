"""Operaciones de memoria explícita sobre SQLite.

El llamador debe obtener user_id de la identidad autenticada. Todas las lecturas y escrituras
incluyen ese propietario en la consulta; los recuerdos de proyecto nunca se consultan de forma
implícita junto a los personales.
"""

import sqlite3
import uuid
from typing import Any

MEMORY_TYPES = frozenset({"episodic", "semantic", "procedural", "contextual"})
MEMORY_STATUSES = frozenset({"active", "archived"})
MAX_CONTENT_CHARS = 8000
MAX_LIST_LIMIT = 100


class MemoryNotFoundError(Exception):
    """El recuerdo no existe o no pertenece al usuario autenticado."""


class MemoryValidationError(ValueError):
    """Los datos del recuerdo no cumplen el contrato."""


def _content(value: Any) -> str:
    if not isinstance(value, str):
        raise MemoryValidationError("El contenido debe ser texto")
    clean = value.strip()
    if not clean or len(clean) > MAX_CONTENT_CHARS:
        raise MemoryValidationError(
            f"El contenido debe tener entre 1 y {MAX_CONTENT_CHARS} caracteres"
        )
    return clean


def _memory_type(value: Any) -> str:
    if not isinstance(value, str) or value not in MEMORY_TYPES:
        raise MemoryValidationError("Tipo de memoria no válido")
    return value


def _status(value: Any) -> str:
    if not isinstance(value, str) or value not in MEMORY_STATUSES:
        raise MemoryValidationError("Estado de memoria no válido")
    return value


def _confidence(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MemoryValidationError("La confianza debe ser un número entre 0 y 1")
    result = float(value)
    if not 0.0 <= result <= 1.0:
        raise MemoryValidationError("La confianza debe ser un número entre 0 y 1")
    return result


def _expiry(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise MemoryValidationError("La caducidad debe ser una marca de tiempo Unix positiva")
    return value


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def _owned_project(db: sqlite3.Connection, user_id: str, project_id: str) -> None:
    row = db.execute(
        "SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ?", (project_id, user_id)
    ).fetchone()
    if row is None:
        raise MemoryNotFoundError(project_id)


def _owned_conversation(db: sqlite3.Connection, user_id: str, conversation_id: str) -> None:
    row = db.execute(
        "SELECT 1 FROM conversations WHERE id = ? AND user_id = ? AND organization_id IS NULL",
        (conversation_id, user_id),
    ).fetchone()
    if row is None:
        raise MemoryNotFoundError(conversation_id)


def create_memory(
    db: sqlite3.Connection,
    user_id: str,
    content: str,
    *,
    memory_type: str,
    project_id: str | None = None,
    source_conversation_id: str | None = None,
    confidence: float = 1.0,
    expires_at: int | None = None,
) -> dict[str, Any]:
    """Crea un recuerdo explícito. No realiza extracción automática ni inferencia de datos."""
    if not user_id:
        raise MemoryValidationError("Se requiere un propietario autenticado")
    clean_content = _content(content)
    clean_type = _memory_type(memory_type)
    clean_confidence = _confidence(confidence)
    clean_expiry = _expiry(expires_at)
    if project_id is not None:
        _owned_project(db, user_id, project_id)
    if source_conversation_id is not None:
        _owned_conversation(db, user_id, source_conversation_id)
    memory_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO memory_items
            (id, user_id, project_id, memory_type, content, source_conversation_id,
             confidence, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            memory_id,
            user_id,
            project_id,
            clean_type,
            clean_content,
            source_conversation_id,
            clean_confidence,
            clean_expiry,
        ),
    )
    row = db.execute(
        "SELECT * FROM memory_items WHERE id = ? AND user_id = ?", (memory_id, user_id)
    ).fetchone()
    if row is None:
        raise RuntimeError("El recuerdo recién creado no se pudo recuperar")
    return _row(row)


def get_memory(db: sqlite3.Connection, user_id: str, memory_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT * FROM memory_items WHERE id = ? AND user_id = ?", (memory_id, user_id)
    ).fetchone()
    if row is None:
        raise MemoryNotFoundError(memory_id)
    return _row(row)


def list_memories(
    db: sqlite3.Connection,
    user_id: str,
    *,
    project_id: str | None = None,
    status: str | None = "active",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Lista un único ámbito: personal (project_id=None) o un proyecto propio."""
    if not user_id:
        raise MemoryValidationError("Se requiere un propietario autenticado")
    if project_id is not None:
        _owned_project(db, user_id, project_id)
    if status is not None:
        _status(status)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST_LIMIT:
        raise MemoryValidationError(f"El límite debe estar entre 1 y {MAX_LIST_LIMIT}")
    if status is None:
        rows = db.execute(
            """SELECT * FROM memory_items WHERE user_id = ? AND project_id IS ?
               ORDER BY created_at DESC, id LIMIT ?""",
            (user_id, project_id, limit),
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT * FROM memory_items WHERE user_id = ? AND project_id IS ? AND status = ?
               ORDER BY created_at DESC, id LIMIT ?""",
            (user_id, project_id, status, limit),
        ).fetchall()
    return [_row(row) for row in rows]


def update_memory(
    db: sqlite3.Connection,
    user_id: str,
    memory_id: str,
    *,
    content: str | None = None,
    memory_type: str | None = None,
    confidence: float | None = None,
    status: str | None = None,
    expires_at: int | None = None,
    update_expiry: bool = False,
) -> dict[str, Any]:
    """Actualiza campos permitidos sin cambiar propietario, proyecto ni procedencia."""
    current = get_memory(db, user_id, memory_id)
    unchanged = (
        content is None
        and memory_type is None
        and confidence is None
        and status is None
        and not update_expiry
    )
    if unchanged:
        return current
    clean_content = current["content"] if content is None else _content(content)
    clean_type = current["memory_type"] if memory_type is None else _memory_type(memory_type)
    clean_confidence = current["confidence"] if confidence is None else _confidence(confidence)
    clean_status = current["status"] if status is None else status
    clean_status = _status(clean_status)
    clean_expiry = _expiry(expires_at) if update_expiry else current["expires_at"]
    db.execute(
        """UPDATE memory_items SET content = ?, memory_type = ?, confidence = ?, status = ?,
           expires_at = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?""",
        (
            clean_content,
            clean_type,
            clean_confidence,
            clean_status,
            clean_expiry,
            memory_id,
            user_id,
        ),
    )
    return get_memory(db, user_id, memory_id)


def delete_memory(db: sqlite3.Connection, user_id: str, memory_id: str) -> None:
    deleted = db.execute(
        "DELETE FROM memory_items WHERE id = ? AND user_id = ?", (memory_id, user_id)
    ).rowcount
    if not deleted:
        raise MemoryNotFoundError(memory_id)


def expire_memories(db: sqlite3.Connection, user_id: str, *, now: int) -> int:
    """Archiva recuerdos caducados del propietario; nunca elimina datos silenciosamente."""
    if not user_id:
        raise MemoryValidationError("Se requiere un propietario autenticado")
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        raise MemoryValidationError("La fecha actual debe ser una marca de tiempo Unix positiva")
    return db.execute(
        """UPDATE memory_items SET status = 'archived', updated_at = CURRENT_TIMESTAMP
           WHERE user_id = ? AND status = 'active' AND expires_at IS NOT NULL
             AND expires_at <= ?""",
        (user_id, now),
    ).rowcount
