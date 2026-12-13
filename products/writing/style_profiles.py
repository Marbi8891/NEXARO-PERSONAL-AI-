"""Perfiles de estilo explícitos para Writing (ADR-0057).

Se almacenan preferencias breves escritas por el usuario, nunca muestras ni documentos fuente.
Cada perfil pertenece a un usuario y las consultas ajenas se presentan como inexistentes.
"""

import sqlite3
import uuid
from typing import Any

MAX_PROFILES_PER_USER = 20
MAX_NAME = 80
MAX_DESCRIPTION = 300
MAX_INSTRUCTIONS = 2_000


class StyleProfileNotFoundError(Exception):
    pass


class StyleProfileValidationError(ValueError):
    """Mensaje de validación apto para el usuario."""


def _clean(data: dict[str, Any], *, partial: bool = False) -> dict[str, str]:
    clean: dict[str, str] = {}
    if not partial or "name" in data:
        name = " ".join(str(data.get("name") or "").split())
        if not name:
            raise StyleProfileValidationError("El nombre del perfil es obligatorio")
        if len(name) > MAX_NAME:
            raise StyleProfileValidationError(f"El nombre no puede superar {MAX_NAME} caracteres")
        clean["name"] = name
    if not partial or "description" in data:
        description = " ".join(str(data.get("description") or "").split())
        if len(description) > MAX_DESCRIPTION:
            raise StyleProfileValidationError(
                f"La descripción no puede superar {MAX_DESCRIPTION} caracteres"
            )
        clean["description"] = description
    if not partial or "instructions" in data:
        instructions = str(data.get("instructions") or "").strip()
        if not instructions:
            raise StyleProfileValidationError("Las preferencias de estilo son obligatorias")
        if len(instructions) > MAX_INSTRUCTIONS:
            raise StyleProfileValidationError(
                f"Las preferencias no pueden superar {MAX_INSTRUCTIONS} caracteres"
            )
        clean["instructions"] = instructions
    return clean


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return dict(row)


def list_profiles(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        """SELECT id, name, description, instructions, created_at, updated_at
           FROM writing_style_profiles WHERE owner_user_id = ?
           ORDER BY updated_at DESC, name""",
        (user_id,),
    ).fetchall()
    return [_row(row) for row in rows]


def get_profile(db: sqlite3.Connection, user_id: str, profile_id: str) -> dict[str, Any]:
    row = db.execute(
        """SELECT id, name, description, instructions, created_at, updated_at
           FROM writing_style_profiles WHERE id = ? AND owner_user_id = ?""",
        (profile_id, user_id),
    ).fetchone()
    if row is None:
        raise StyleProfileNotFoundError(profile_id)
    return _row(row)


def create_profile(
    db: sqlite3.Connection, user_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    clean = _clean(data)
    (count,) = db.execute(
        "SELECT COUNT(*) FROM writing_style_profiles WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_PROFILES_PER_USER:
        raise StyleProfileValidationError(
            f"Máximo {MAX_PROFILES_PER_USER} perfiles de estilo por usuario"
        )
    profile_id = str(uuid.uuid4())
    try:
        db.execute(
            """INSERT INTO writing_style_profiles
               (id, owner_user_id, name, description, instructions)
               VALUES (?, ?, ?, ?, ?)""",
            (
                profile_id,
                user_id,
                clean["name"],
                clean["description"],
                clean["instructions"],
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise StyleProfileValidationError("Ya existe un perfil con ese nombre") from exc
    return get_profile(db, user_id, profile_id)


def update_profile(
    db: sqlite3.Connection, user_id: str, profile_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    current = get_profile(db, user_id, profile_id)
    clean = _clean(data, partial=True)
    merged = {**current, **clean}
    try:
        db.execute(
            """UPDATE writing_style_profiles
               SET name = ?, description = ?, instructions = ?, updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND owner_user_id = ?""",
            (
                merged["name"],
                merged["description"],
                merged["instructions"],
                profile_id,
                user_id,
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise StyleProfileValidationError("Ya existe un perfil con ese nombre") from exc
    return get_profile(db, user_id, profile_id)


def delete_profile(db: sqlite3.Connection, user_id: str, profile_id: str) -> None:
    get_profile(db, user_id, profile_id)
    db.execute(
        "DELETE FROM writing_style_profiles WHERE id = ? AND owner_user_id = ?",
        (profile_id, user_id),
    )
