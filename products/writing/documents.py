"""Documentos de escritura (ADR-0028).

Solo su propietario los ve: para cualquier otro usuario no existen (404). Pueden pertenecer a un
proyecto propio. Cada guardado que cambia título o contenido crea una versión; se conservan las
últimas `MAX_VERSIONS` y restaurar crea una versión nueva (el historial no se reescribe).
"""

import sqlite3
import uuid
from typing import Any

KINDS = ("document", "email", "report", "article", "cv", "cover_letter", "proposal")
MAX_TITLE = 200
MAX_CONTENT = 200_000
MAX_DOCUMENTS_PER_USER = 500
MAX_VERSIONS = 50


class WritingNotFoundError(Exception):
    pass


class WritingValidationError(ValueError):
    """Mensaje apto para el usuario."""


def _clean(data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if not partial or "title" in data:
        title = " ".join(str(data.get("title") or "").split())
        if not title:
            raise WritingValidationError("El título es obligatorio")
        if len(title) > MAX_TITLE:
            raise WritingValidationError(f"El título no puede superar {MAX_TITLE} caracteres")
        clean["title"] = title
    if not partial or "kind" in data:
        kind = data.get("kind") or "document"
        if kind not in KINDS:
            raise WritingValidationError("Tipo de documento no válido")
        clean["kind"] = kind
    if not partial or "content" in data:
        content = str(data.get("content") or "")
        if len(content) > MAX_CONTENT:
            raise WritingValidationError(f"El texto no puede superar {MAX_CONTENT} caracteres")
        clean["content"] = content
    if not partial or "project_id" in data:
        clean["project_id"] = data.get("project_id") or None
    return clean


def _check_project(db: sqlite3.Connection, user_id: str, project_id: str | None) -> None:
    if project_id is None:
        return
    owned = db.execute(
        "SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ?", (project_id, user_id)
    ).fetchone()
    if owned is None:
        raise WritingNotFoundError(project_id)  # un proyecto ajeno no existe para este usuario


def list_documents(
    db: sqlite3.Connection, user_id: str, project_id: str | None = None
) -> list[dict[str, Any]]:
    """Sin el contenido (puede ser largo): título, tipo, proyecto, tamaño y fechas."""
    rows = db.execute(
        """
        SELECT id, title, kind, project_id, length(content) AS characters, created_at, updated_at
        FROM writing_documents
        WHERE owner_user_id = ? AND (? IS NULL OR project_id = ?)
        ORDER BY updated_at DESC, title
        """,
        (user_id, project_id, project_id),
    ).fetchall()
    return [dict(r) for r in rows]


def get_document(db: sqlite3.Connection, user_id: str, document_id: str) -> dict[str, Any]:
    row = db.execute(
        """
        SELECT d.id, d.title, d.kind, d.project_id, d.content, d.created_at, d.updated_at,
               (SELECT MAX(version) FROM writing_versions WHERE document_id = d.id) AS version
        FROM writing_documents d WHERE d.id = ? AND d.owner_user_id = ?
        """,
        (document_id, user_id),
    ).fetchone()
    if row is None:
        raise WritingNotFoundError(document_id)
    return dict(row)


def _snapshot(db: sqlite3.Connection, document_id: str, title: str, content: str) -> None:
    (last,) = db.execute(
        "SELECT COALESCE(MAX(version), 0) FROM writing_versions WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    db.execute(
        "INSERT INTO writing_versions (document_id, version, title, content) VALUES (?, ?, ?, ?)",
        (document_id, last + 1, title, content),
    )
    # Solo las últimas MAX_VERSIONS: el historial no crece sin límite.
    db.execute(
        "DELETE FROM writing_versions WHERE document_id = ? AND version <= ?",
        (document_id, last + 1 - MAX_VERSIONS),
    )


def create_document(db: sqlite3.Connection, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    clean = _clean(data, partial=False)
    _check_project(db, user_id, clean["project_id"])
    (count,) = db.execute(
        "SELECT COUNT(*) FROM writing_documents WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_DOCUMENTS_PER_USER:
        raise WritingValidationError(f"Máximo {MAX_DOCUMENTS_PER_USER} documentos por usuario")
    document_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO writing_documents (id, owner_user_id, project_id, title, kind, content)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            document_id,
            user_id,
            clean["project_id"],
            clean["title"],
            clean["kind"],
            clean["content"],
        ),
    )
    _snapshot(db, document_id, clean["title"], clean["content"])
    return get_document(db, user_id, document_id)


def update_document(
    db: sqlite3.Connection, user_id: str, document_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    current = get_document(db, user_id, document_id)
    merged = {**current, **_clean(data, partial=True)}
    _check_project(db, user_id, merged["project_id"])
    db.execute(
        """
        UPDATE writing_documents SET title = ?, kind = ?, content = ?, project_id = ?,
               updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND owner_user_id = ?
        """,
        (
            merged["title"],
            merged["kind"],
            merged["content"],
            merged["project_id"],
            document_id,
            user_id,
        ),
    )
    if (merged["title"], merged["content"]) != (current["title"], current["content"]):
        _snapshot(db, document_id, merged["title"], merged["content"])
    return get_document(db, user_id, document_id)


def delete_document(db: sqlite3.Connection, user_id: str, document_id: str) -> None:
    get_document(db, user_id, document_id)
    db.execute(
        "DELETE FROM writing_documents WHERE id = ? AND owner_user_id = ?", (document_id, user_id)
    )


def list_versions(db: sqlite3.Connection, user_id: str, document_id: str) -> list[dict[str, Any]]:
    get_document(db, user_id, document_id)
    rows = db.execute(
        """
        SELECT version, title, length(content) AS characters, created_at FROM writing_versions
        WHERE document_id = ? ORDER BY version DESC
        """,
        (document_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def restore_version(
    db: sqlite3.Connection, user_id: str, document_id: str, version: int
) -> dict[str, Any]:
    get_document(db, user_id, document_id)
    row = db.execute(
        "SELECT title, content FROM writing_versions WHERE document_id = ? AND version = ?",
        (document_id, version),
    ).fetchone()
    if row is None:
        raise WritingNotFoundError(f"{document_id}@{version}")
    restored = {"title": row["title"], "content": row["content"]}
    return update_document(db, user_id, document_id, restored)
