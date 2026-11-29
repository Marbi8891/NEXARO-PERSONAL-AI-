"""Proyectos personales (ADR-0027).

Un proyecto agrupa conversaciones y aporta contexto controlado:

- `instructions`: se añaden al prompt de sistema, delimitadas y subordinadas a las reglas de la
  plataforma (igual que las de un agente personal).
- `document_organization_id`: organización cuyos documentos el chat PROPONE consultar. Nunca se
  consultan sin que el usuario lo marque en el chat, y el permiso se comprueba en cada mensaje.
- `agent` y `model`: preferencias que el chat preselecciona; el usuario puede cambiarlas.

Solo su propietario lo ve, lo usa o lo cambia; para cualquier otro usuario no existe (404).
Borrar un proyecto no borra sus conversaciones: quedan sin proyecto.
"""

import re
import sqlite3
import uuid
from typing import Any

MAX_NAME = 80
MAX_DESCRIPTION = 500
MAX_INSTRUCTIONS = 8000
MAX_PROJECTS_PER_USER = 100
MODEL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}$")
AGENT_PATTERN = re.compile(r"^[a-z0-9-]{1,64}$")
FIELDS = ("name", "description", "instructions", "document_organization_id", "agent", "model")


class ProjectNotFoundError(Exception):
    pass


class ProjectValidationError(ValueError):
    """Mensaje apto para el usuario."""


def _text(value: Any, limit: int, field: str, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ProjectValidationError(f"El campo «{field}» es obligatorio")
    if len(text) > limit:
        raise ProjectValidationError(f"El campo «{field}» no puede superar {limit} caracteres")
    return text


def _optional(value: Any, pattern: re.Pattern[str], field: str) -> str | None:
    if value in (None, "", "auto"):
        return None
    text = str(value).strip()
    if not pattern.fullmatch(text):
        raise ProjectValidationError(f"Valor no válido para «{field}»")
    return text


def validate(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """Normaliza los campos recibidos. `partial`: solo los presentes (PATCH)."""
    clean: dict[str, Any] = {}
    if not partial or "name" in data:
        clean["name"] = " ".join(_text(data.get("name"), MAX_NAME, "nombre", required=True).split())
    if not partial or "description" in data:
        clean["description"] = _text(data.get("description"), MAX_DESCRIPTION, "descripción")
    if not partial or "instructions" in data:
        clean["instructions"] = _text(data.get("instructions"), MAX_INSTRUCTIONS, "instrucciones")
    if not partial or "agent" in data:
        clean["agent"] = _optional(data.get("agent"), AGENT_PATTERN, "agente")
    if not partial or "model" in data:
        clean["model"] = _optional(data.get("model"), MODEL_PATTERN, "modelo")
    if not partial or "document_organization_id" in data:
        org = data.get("document_organization_id")
        clean["document_organization_id"] = str(org) if org else None
    return clean


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def list_projects(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    """Proyectos del usuario con su número de conversaciones y su última actividad.

    Una sola consulta (sin N+1); la última actividad usa el índice (conversation_id, id)."""
    rows = db.execute(
        """
        SELECT p.id, p.name, p.description, p.document_organization_id, p.agent, p.model,
               p.created_at, p.updated_at,
               length(p.instructions) > 0 AS has_instructions,
               COUNT(c.id) AS conversation_count,
               MAX(COALESCE(
                   (SELECT MAX(m.created_at) FROM messages m WHERE m.conversation_id = c.id),
                   c.created_at
               )) AS last_activity
        FROM projects p
        LEFT JOIN conversations c ON c.project_id = p.id AND c.user_id = p.owner_user_id
        WHERE p.owner_user_id = ?
        GROUP BY p.id
        ORDER BY COALESCE(last_activity, p.updated_at) DESC, p.name
        """,
        (user_id,),
    ).fetchall()
    return [{**_row(r), "has_instructions": bool(r["has_instructions"])} for r in rows]


def get_project(db: sqlite3.Connection, user_id: str, project_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT * FROM projects WHERE id = ? AND owner_user_id = ?", (project_id, user_id)
    ).fetchone()
    if row is None:
        raise ProjectNotFoundError(project_id)
    project = _row(row)
    project.pop("owner_user_id", None)
    return project


def project_conversations(
    db: sqlite3.Connection, user_id: str, project_id: str
) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT c.id, c.created_at,
               COALESCE(c.title, (SELECT content FROM messages WHERE conversation_id = c.id
                                  AND role = 'user' ORDER BY id ASC LIMIT 1)) AS title,
               (SELECT COUNT(*) FROM messages WHERE conversation_id = c.id) AS message_count,
               (SELECT MAX(created_at) FROM messages WHERE conversation_id = c.id) AS last_activity
        FROM conversations c
        WHERE c.user_id = ? AND c.project_id = ? AND c.organization_id IS NULL
        ORDER BY COALESCE(last_activity, c.created_at) DESC
        """,
        (user_id, project_id),
    ).fetchall()
    return [_row(r) for r in rows]


def create_project(db: sqlite3.Connection, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    clean = validate(data)
    (count,) = db.execute(
        "SELECT COUNT(*) FROM projects WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_PROJECTS_PER_USER:
        raise ProjectValidationError(f"Máximo {MAX_PROJECTS_PER_USER} proyectos por usuario")
    project_id = str(uuid.uuid4())
    try:
        db.execute(
            """
            INSERT INTO projects (id, owner_user_id, name, description, instructions,
                                  document_organization_id, agent, model)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (project_id, user_id, *(clean[f] for f in FIELDS)),
        )
    except sqlite3.IntegrityError as exc:
        raise ProjectValidationError("Ya tienes un proyecto con ese nombre") from exc
    return get_project(db, user_id, project_id)


def update_project(
    db: sqlite3.Connection, user_id: str, project_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    current = get_project(db, user_id, project_id)  # 404 si no es suyo
    merged = {**{field: current[field] for field in FIELDS}, **validate(data, partial=True)}
    # Sentencia fija con todas las columnas (sin SQL construido a partir de los campos recibidos).
    try:
        db.execute(
            """
            UPDATE projects SET name = ?, description = ?, instructions = ?,
                   document_organization_id = ?, agent = ?, model = ?,
                   updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND owner_user_id = ?
            """,
            (*(merged[f] for f in FIELDS), project_id, user_id),
        )
    except sqlite3.IntegrityError as exc:
        raise ProjectValidationError("Ya tienes un proyecto con ese nombre") from exc
    return get_project(db, user_id, project_id)


def delete_project(db: sqlite3.Connection, user_id: str, project_id: str) -> int:
    """Borra el proyecto; sus conversaciones quedan sin proyecto. Devuelve cuántas había."""
    get_project(db, user_id, project_id)
    detached = db.execute(
        "UPDATE conversations SET project_id = NULL WHERE project_id = ? AND user_id = ?",
        (project_id, user_id),
    ).rowcount
    db.execute("DELETE FROM projects WHERE id = ? AND owner_user_id = ?", (project_id, user_id))
    return detached


def set_conversation_project(
    db: sqlite3.Connection, user_id: str, conversation_id: str, project_id: str | None
) -> None:
    """Mueve una conversación propia (de la web) a un proyecto propio, o la saca (None)."""
    if project_id is not None:
        get_project(db, user_id, project_id)
    updated = db.execute(
        "UPDATE conversations SET project_id = ? WHERE id = ? AND user_id = ? "
        "AND organization_id IS NULL",
        (project_id, conversation_id, user_id),
    ).rowcount
    if not updated:
        raise ProjectNotFoundError(conversation_id)


def project_for_conversation(
    db: sqlite3.Connection, user_id: str, conversation_id: str
) -> dict[str, Any] | None:
    row = db.execute(
        """
        SELECT p.id, p.name, p.instructions FROM conversations c
        JOIN projects p ON p.id = c.project_id AND p.owner_user_id = c.user_id
        WHERE c.id = ? AND c.user_id = ?
        """,
        (conversation_id, user_id),
    ).fetchone()
    return _row(row) if row else None


def message_context(db: sqlite3.Connection, user_id: str, conversation_id: str) -> dict[str, Any]:
    """Qué contexto de proyecto y modelo usa una conversación, para mostrarlo al usuario
    (ADR-0027). Sin contenido: solo qué se usa. Las instrucciones no se devuelven."""
    row = db.execute(
        """
        SELECT c.model, p.id AS project_id, p.name AS project_name,
               length(trim(COALESCE(p.instructions, ''))) > 0 AS has_instructions
        FROM conversations c
        LEFT JOIN projects p ON p.id = c.project_id AND p.owner_user_id = c.user_id
        WHERE c.id = ? AND c.user_id = ?
        """,
        (conversation_id, user_id),
    ).fetchone()
    if row is None:
        return {"project": None, "model": None}
    project = None
    if row["project_id"] is not None:
        project = {
            "id": row["project_id"],
            "name": row["project_name"],
            "instructions": bool(row["has_instructions"]),
        }
    return {"project": project, "model": row["model"]}
