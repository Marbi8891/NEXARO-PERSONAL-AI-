"""Recuperación de contraseña (ADR-0056).

- Token de 256 bits; en la base solo su SHA-256. Un solo uso, caducidad corta (≤15 min).
- Pedir un enlace nuevo invalida los anteriores sin usar.
- Consumir el token, cambiar la contraseña y revocar todas las sesiones ocurre en la misma
  transacción. El MFA NO se toca: tras restablecer la contraseña se sigue pidiendo.
"""

import hashlib
import secrets
import sqlite3
import time
import uuid

from nexaro_core.identity.service import set_password


class ResetTokenError(Exception):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_reset_token(
    db: sqlite3.Connection, email: str, *, ttl_seconds: int
) -> tuple[str, str, str] | None:
    """(user_id, email, token) si la cuenta existe y puede entrar; None si no (sin distinguir)."""
    if not 60 <= ttl_seconds <= 900:
        raise ValueError("La caducidad debe estar entre 60 y 900 segundos")
    user = db.execute(
        """
        SELECT id, email FROM users
        WHERE email = ? COLLATE NOCASE AND is_active = 1 AND approval_status = 'approved'
        """,
        (email.strip(),),
    ).fetchone()
    if user is None:
        return None
    now = int(time.time())
    db.execute(
        "UPDATE password_reset_tokens SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
        (now, user["id"]),
    )
    token = secrets.token_urlsafe(32)
    db.execute(
        """
        INSERT INTO password_reset_tokens (id, user_id, token_hash, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), user["id"], _hash(token), now, now + ttl_seconds),
    )
    return user["id"], user["email"], token


def reset_password_with_token(db: sqlite3.Connection, token: str, new_password: str) -> str:
    """Consume el token y fija la contraseña. Devuelve el user_id. Revoca todas sus sesiones."""
    if not isinstance(token, str) or not 20 <= len(token) <= 128:
        raise ResetTokenError("El enlace no es válido o ha caducado")
    now = int(time.time())
    row = db.execute(
        """
        SELECT password_reset_tokens.id, users.id AS user_id
        FROM password_reset_tokens JOIN users ON users.id = password_reset_tokens.user_id
        WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
          AND users.is_active = 1 AND users.approval_status = 'approved'
        """,
        (_hash(token), now),
    ).fetchone()
    if row is None:
        raise ResetTokenError("El enlace no es válido o ha caducado")
    set_password(db, row["user_id"], new_password)  # ValueError si no cumple la política
    cursor = db.execute(
        "UPDATE password_reset_tokens SET used_at = ? WHERE id = ? AND used_at IS NULL",
        (now, row["id"]),
    )
    if cursor.rowcount != 1:  # otra petición lo consumió a la vez
        raise ResetTokenError("El enlace no es válido o ha caducado")
    db.execute(
        "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now)), row["user_id"]),
    )
    return str(row["user_id"])
