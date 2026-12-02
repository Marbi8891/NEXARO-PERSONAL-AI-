"""Emparejamiento y credenciales revocables de instalaciones de escritorio."""

import hashlib
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from nexaro_core.database import begin_write

CREDENTIAL_MARKER = "nxr_d_"
PAIRING_TTL = timedelta(minutes=5)
DEVICE_TTL = timedelta(days=30)
DEVICE_SCOPES = (
    "chat:write",
    "conversations:read",
    "workspaces:read",
    "workspaces:write",
    "patches:propose",
    "patches:apply",
    "factory:instantiate",
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def start_pairing(db: sqlite3.Connection, device_name: str) -> dict[str, Any]:
    """Crea un pairing y devuelve a Electron un token de aprobación y un verificador separados."""
    name = " ".join(device_name.split())[:80]
    if not name:
        raise ValueError("El nombre del dispositivo es obligatorio")
    pairing_id = str(uuid.uuid4())
    approval_token = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(32)
    now = _now()
    db.execute(
        """
        INSERT INTO desktop_pairings
            (id, device_name, approval_token_hash, verifier_hash, status, created_at, expires_at)
        VALUES (?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            pairing_id,
            name,
            _hash(approval_token),
            _hash(verifier),
            _iso(now),
            _iso(now + PAIRING_TTL),
        ),
    )
    return {
        "pairing_id": pairing_id,
        "approval_token": approval_token,
        "verifier": verifier,
        "expires_at": _iso(now + PAIRING_TTL),
    }


def get_pairing_request(db: sqlite3.Connection, approval_token: str) -> dict[str, Any] | None:
    """Devuelve los datos mínimos de una solicitud vinculada a un token opaco."""
    if (
        not isinstance(approval_token, str)
        or not 32 <= len(approval_token) <= 128
        or any(
            char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
            for char in approval_token
        )
    ):
        return None
    now = _iso(_now())
    row = db.execute(
        """
        SELECT device_name, expires_at FROM desktop_pairings
        WHERE approval_token_hash = ? AND status = 'pending' AND expires_at > ?
        """,
        (_hash(approval_token), now),
    ).fetchone()
    if row is None:
        return None
    return {
        "device_name": row["device_name"],
        "expires_at": row["expires_at"],
        "requested_scopes": list(DEVICE_SCOPES),
    }


def approve_pairing(
    db: sqlite3.Connection, user_id: str, approval_token: str
) -> dict[str, Any] | None:
    """Aprueba una solicitud usando el token opaco de un solo uso."""
    begin_write(db)
    if (
        not isinstance(approval_token, str)
        or not 32 <= len(approval_token) <= 128
        or any(
            char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
            for char in approval_token
        )
    ):
        return None
    now = _iso(_now())
    row = db.execute(
        """
        SELECT id, device_name FROM desktop_pairings
        WHERE approval_token_hash = ? AND status = 'pending' AND expires_at > ?
        """,
        (_hash(approval_token), now),
    ).fetchone()
    if row is None:
        return None
    changed = db.execute(
        """
        UPDATE desktop_pairings
        SET status = 'approved', user_id = ?, approved_at = ?
        WHERE id = ? AND status = 'pending' AND expires_at > ?
        """,
        (user_id, now, row["id"], now),
    ).rowcount
    if changed != 1:
        return None
    return {"pairing_id": row["id"], "device_name": row["device_name"], "approved": True}


def consume_pairing(db: sqlite3.Connection, pairing_id: str, verifier: str) -> dict[str, Any]:
    """Consulta estado y, tras aprobación, emite una credencial de dispositivo una sola vez."""
    begin_write(db)
    row = db.execute("SELECT * FROM desktop_pairings WHERE id = ?", (pairing_id,)).fetchone()
    if row is None or not secrets.compare_digest(row["verifier_hash"], _hash(verifier)):
        return {"status": "invalid"}
    now = _now()
    now_text = _iso(now)
    if row["expires_at"] <= now_text and row["status"] in ("pending", "approved"):
        db.execute(
            """
            UPDATE desktop_pairings SET status = 'expired'
            WHERE id = ? AND status IN ('pending', 'approved')
            """,
            (pairing_id,),
        )
        return {"status": "expired"}
    if row["status"] == "pending":
        return {"status": "pending"}
    if row["status"] != "approved" or not row["user_id"]:
        return {"status": row["status"]}

    user = db.execute(
        "SELECT id FROM users WHERE id = ? AND is_active = 1 AND approval_status = 'approved'",
        (row["user_id"],),
    ).fetchone()
    if user is None:
        db.execute("UPDATE desktop_pairings SET status = 'rejected' WHERE id = ?", (pairing_id,))
        return {"status": "rejected"}

    device_id = str(uuid.uuid4())
    token = CREDENTIAL_MARKER + secrets.token_urlsafe(32)
    expires_at = _iso(now + DEVICE_TTL)
    db.execute(
        """
        INSERT INTO desktop_devices
            (id, user_id, name, token_hash, token_prefix, scopes, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            device_id,
            row["user_id"],
            row["device_name"],
            _hash(token),
            token[:12],
            ",".join(DEVICE_SCOPES),
            now_text,
            expires_at,
        ),
    )
    changed = db.execute(
        """
        UPDATE desktop_pairings SET status = 'consumed', consumed_at = ?
        WHERE id = ? AND status = 'approved'
        """,
        (now_text, pairing_id),
    ).rowcount
    if changed != 1:
        db.execute("DELETE FROM desktop_devices WHERE id = ?", (device_id,))
        return {"status": "consumed"}
    return {
        "status": "authorized",
        "device_id": device_id,
        "device_token": token,
        "expires_at": expires_at,
        "scopes": list(DEVICE_SCOPES),
    }


def authenticate_device(db: sqlite3.Connection, token: str) -> dict[str, Any] | None:
    if not token.startswith(CREDENTIAL_MARKER) or len(token) > 200:
        return None
    row = db.execute(
        """
        SELECT d.id AS device_id, d.user_id, d.name AS device_name, d.scopes,
               u.email, u.role
        FROM desktop_devices d
        JOIN users u ON u.id = d.user_id
        WHERE d.token_hash = ? AND d.revoked_at IS NULL AND d.expires_at > ?
          AND u.is_active = 1 AND u.approval_status = 'approved'
        """,
        (_hash(token), _iso(_now())),
    ).fetchone()
    if row is None:
        return None
    db.execute(
        "UPDATE desktop_devices SET last_used_at = ? WHERE id = ?",
        (_iso(_now()), row["device_id"]),
    )
    return {
        "device_id": row["device_id"],
        "device_name": row["device_name"],
        "user": {"id": row["user_id"], "email": row["email"], "role": row["role"]},
        "scopes": row["scopes"].split(","),
    }


def list_devices(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT id, name, token_prefix, scopes, created_at, expires_at, last_used_at, revoked_at
        FROM desktop_devices WHERE user_id = ? ORDER BY created_at DESC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            **dict(row),
            "scopes": row["scopes"].split(","),
            "status": "revoked"
            if row["revoked_at"]
            else ("expired" if row["expires_at"] <= _iso(_now()) else "active"),
        }
        for row in rows
    ]


def revoke_device(db: sqlite3.Connection, user_id: str, device_id: str) -> bool:
    now = _iso(_now())
    changed = db.execute(
        """
        UPDATE desktop_devices SET revoked_at = ?
        WHERE id = ? AND user_id = ? AND revoked_at IS NULL
        """,
        (now, device_id, user_id),
    ).rowcount
    return changed == 1
