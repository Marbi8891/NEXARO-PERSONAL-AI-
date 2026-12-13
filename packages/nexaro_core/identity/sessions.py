"""Sesiones de IAM (ADR-0056): nivel de autenticación, inactividad, rotación y dispositivos.

El token de sesión sigue siendo opaco y solo se guarda su SHA-256 (ADR-0003). Aquí se añade:

- `aal`: 1 = solo contraseña, 2 = contraseña + segundo factor, o passkey.
- Caducidad por inactividad: `last_seen_at` se actualiza como mucho una vez por minuto para no
  convertir cada petición en una escritura (SQLite tiene un solo escritor).
- Rotación: al subir de nivel se cambia el token (el anterior deja de valer).
- Reautenticación: `reauth_at` marca la última vez que el usuario volvió a demostrar quién es.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from nexaro_core.security import create_session_token, hash_session_token

LAST_SEEN_RESOLUTION = timedelta(seconds=60)
USER_AGENT_MAX = 256
IP_MAX = 64


def utc_iso(value: datetime | None = None) -> str:
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        raise ValueError("La fecha debe incluir zona horaria")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_ts(value: str | None) -> datetime | None:
    """Admite ISO 8601 con zona y el formato de CURRENT_TIMESTAMP de SQLite (UTC sin zona)."""
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class SessionInfo:
    session_id: str
    user_id: str
    email: str
    role: str
    aal: int
    auth_method: str
    created_at: datetime
    reauth_at: datetime | None
    has_mfa_factor: bool = False
    platform_mfa_required: bool = False

    def user(self) -> dict[str, Any]:
        return {"id": self.user_id, "email": self.email, "role": self.role}

    def reauthenticated_within(self, window: timedelta, now: datetime | None = None) -> bool:
        current = now or datetime.now(timezone.utc)
        return self.reauth_at is not None and current - self.reauth_at <= window


def create_iam_session(
    db: sqlite3.Connection,
    user_id: str,
    *,
    lifetime: timedelta,
    aal: int = 1,
    auth_method: str = "password",
    user_agent: str | None = None,
    ip: str | None = None,
    now: datetime | None = None,
) -> tuple[str, str]:
    """Crea una sesión y devuelve (token, session_id). El llamador confirma la transacción."""
    if aal not in (1, 2):
        raise ValueError("Nivel de autenticación no válido")
    if lifetime.total_seconds() <= 0:
        raise ValueError("La duración de la sesión debe ser positiva")
    current = now or datetime.now(timezone.utc)
    token = create_session_token()
    session_id = str(uuid4())
    db.execute(
        """
        INSERT INTO sessions (id, user_id, token_hash, expires_at, aal, auth_method,
                              last_seen_at, reauth_at, user_agent, ip)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            user_id,
            hash_session_token(token),
            utc_iso(current + lifetime),
            aal,
            auth_method,
            utc_iso(current),
            utc_iso(current),  # acabar de autenticarse cuenta como reautenticación
            (user_agent or "")[:USER_AGENT_MAX] or None,
            (ip or "")[:IP_MAX] or None,
        ),
    )
    db.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (utc_iso(current), user_id))
    return token, session_id


def resolve_session(
    db: sqlite3.Connection,
    token: str,
    *,
    idle_timeout: timedelta,
    now: datetime | None = None,
) -> SessionInfo | None:
    """Sesión vigente (no revocada, no caducada, no inactiva y de un usuario activo)."""
    if not isinstance(token, str) or not token:
        return None
    current = now or datetime.now(timezone.utc)
    row = db.execute(
        """
        SELECT sessions.id AS session_id, sessions.created_at, sessions.last_seen_at,
               sessions.reauth_at, sessions.aal, sessions.auth_method,
               users.id AS user_id, users.email, users.role,
               (EXISTS(SELECT 1 FROM user_totp t
                       WHERE t.user_id = users.id AND t.confirmed_at IS NOT NULL)
                OR EXISTS(SELECT 1 FROM user_passkeys p WHERE p.user_id = users.id))
                 AS has_mfa_factor,
               EXISTS(SELECT 1 FROM app_settings
                      WHERE key = 'mfa_required_all' AND value = '1') AS platform_mfa_required
        FROM sessions
        JOIN users ON users.id = sessions.user_id
        WHERE sessions.token_hash = ?
          AND sessions.revoked_at IS NULL
          AND sessions.expires_at > ?
          AND users.is_active = 1
          AND users.approval_status = 'approved'
        LIMIT 1
        """,
        (hash_session_token(token), utc_iso(current)),
    ).fetchone()
    if row is None:
        return None
    created = parse_ts(row["created_at"]) or current
    last_seen = parse_ts(row["last_seen_at"]) or created
    if current - last_seen > idle_timeout:
        return None
    if current - last_seen >= LAST_SEEN_RESOLUTION:
        db.execute(
            "UPDATE sessions SET last_seen_at = ? WHERE id = ?",
            (utc_iso(current), row["session_id"]),
        )
    return SessionInfo(
        session_id=row["session_id"],
        user_id=row["user_id"],
        email=row["email"],
        role=row["role"],
        aal=int(row["aal"]),
        auth_method=row["auth_method"],
        created_at=created,
        reauth_at=parse_ts(row["reauth_at"]),
        has_mfa_factor=bool(row["has_mfa_factor"]),
        platform_mfa_required=bool(row["platform_mfa_required"]),
    )


def elevate_session(db: sqlite3.Connection, session_id: str, *, now: datetime | None = None) -> str:
    """Sube la sesión a aal2 y rota su token. Devuelve el token nuevo."""
    token = create_session_token()
    cursor = db.execute(
        """
        UPDATE sessions SET aal = 2, token_hash = ?, reauth_at = ?, last_seen_at = ?
        WHERE id = ? AND revoked_at IS NULL
        """,
        (hash_session_token(token), utc_iso(now), utc_iso(now), session_id),
    )
    if cursor.rowcount != 1:
        raise LookupError("Sesión no encontrada")
    return token


def mark_reauthenticated(
    db: sqlite3.Connection, session_id: str, *, now: datetime | None = None
) -> None:
    db.execute("UPDATE sessions SET reauth_at = ? WHERE id = ?", (utc_iso(now), session_id))


def describe_user_agent(user_agent: str | None) -> dict[str, str]:
    """Navegador y sistema a partir del User-Agent. Solo informativo: el cliente lo controla."""
    ua = user_agent or ""
    browser = "Desconocido"
    for marker, name in (
        ("Edg/", "Edge"),
        ("OPR/", "Opera"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    ):
        if marker in ua:
            browser = name
            break
    system = "Desconocido"
    for marker, name in (
        ("Android", "Android"),
        ("iPhone", "iOS"),
        ("iPad", "iPadOS"),
        ("Windows", "Windows"),
        ("Mac OS X", "macOS"),
        ("Linux", "Linux"),
    ):
        if marker in ua:
            system = name
            break
    if browser == "Desconocido" and system == "Desconocido" and ua:
        browser = "Cliente HTTP"
    return {"browser": browser, "os": system}


def device_key(user_agent: str | None) -> str:
    d = describe_user_agent(user_agent)
    return f"{d['browser']}|{d['os']}"


def is_new_device(
    db: sqlite3.Connection,
    user_id: str,
    user_agent: str | None,
    *,
    exclude_session_id: str,
    lookback: timedelta = timedelta(days=90),
    now: datetime | None = None,
) -> bool:
    """True si el usuario no ha usado este navegador y sistema en los últimos `lookback` días."""
    since = utc_iso((now or datetime.now(timezone.utc)) - lookback)
    key = device_key(user_agent)
    rows = db.execute(
        "SELECT user_agent FROM sessions WHERE user_id = ? AND id != ? AND expires_at > ?",
        (user_id, exclude_session_id, since),
    ).fetchall()
    return all(device_key(r["user_agent"]) != key for r in rows)


def list_user_sessions(
    db: sqlite3.Connection, user_id: str, *, idle_timeout: timedelta, now: datetime | None = None
) -> list[dict[str, Any]]:
    current = now or datetime.now(timezone.utc)
    rows = db.execute(
        """
        SELECT id, created_at, last_seen_at, aal, auth_method, user_agent, ip
        FROM sessions
        WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?
        ORDER BY COALESCE(last_seen_at, created_at) DESC
        """,
        (user_id, utc_iso(current)),
    ).fetchall()
    result = []
    for row in rows:
        created = parse_ts(row["created_at"]) or current
        last_seen = parse_ts(row["last_seen_at"]) or created
        if current - last_seen > idle_timeout:
            continue
        result.append(
            {
                "id": row["id"],
                "created_at": utc_iso(created),
                "last_seen_at": utc_iso(last_seen),
                "aal": int(row["aal"]),
                "auth_method": row["auth_method"],
                "ip": row["ip"],
                **describe_user_agent(row["user_agent"]),
            }
        )
    return result


def revoke_session_id(
    db: sqlite3.Connection, user_id: str, session_id: str, *, now: datetime | None = None
) -> bool:
    """Revoca una sesión del propio usuario. False si no existe o no es suya."""
    cursor = db.execute(
        "UPDATE sessions SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
        (utc_iso(now), session_id, user_id),
    )
    return cursor.rowcount == 1


def revoke_sessions_except(
    db: sqlite3.Connection,
    user_id: str,
    keep_session_id: str | None,
    *,
    now: datetime | None = None,
) -> int:
    cursor = db.execute(
        "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL"
        " AND id IS NOT ?",
        (utc_iso(now), user_id, keep_session_id),
    )
    return cursor.rowcount
