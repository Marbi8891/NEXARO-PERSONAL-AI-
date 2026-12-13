"""Consultas y acciones de administración de IAM (ADR-0056).

Nunca devuelven hashes, secretos TOTP, claves públicas ni códigos: solo estados y recuentos.
Las listas usan subconsultas en una sola sentencia (sin N+1).
"""

import sqlite3
from datetime import datetime, timezone
from typing import Any

from nexaro_core.identity.sessions import describe_user_agent


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def list_users_security(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT u.id, u.email, u.role, u.is_active, u.approval_status, u.created_at,
               u.last_login_at,
               EXISTS(SELECT 1 FROM user_totp t
                      WHERE t.user_id = u.id AND t.confirmed_at IS NOT NULL) AS totp,
               (SELECT COUNT(*) FROM user_passkeys p WHERE p.user_id = u.id) AS passkeys,
               (SELECT COUNT(*) FROM sessions s
                WHERE s.user_id = u.id AND s.revoked_at IS NULL AND s.expires_at > ?)
                 AS active_sessions
        FROM users u
        ORDER BY u.created_at DESC, u.email COLLATE NOCASE
        """,
        (_now_iso(),),
    ).fetchall()
    users = []
    for row in rows:
        item = dict(row)
        item["totp"] = bool(item["totp"])
        item["mfa"] = item["totp"] or item["passkeys"] > 0
        users.append(item)
    return users


def iam_summary(db: sqlite3.Connection, *, days: int) -> dict[str, Any]:
    """Cifras de IAM para el panel de administración (cuentas, MFA, sesiones y eventos)."""
    days = max(1, min(days, 365))
    accounts = db.execute(
        """
        SELECT COUNT(*) AS total,
               COALESCE(SUM(is_active = 1 AND approval_status = 'approved'), 0) AS active,
               COALESCE(SUM(is_active = 0 AND approval_status = 'approved'), 0) AS blocked,
               COALESCE(SUM(approval_status = 'pending'), 0) AS pending,
               COALESCE(SUM(mfa), 0) AS with_mfa,
               COALESCE(SUM(role = 'admin' AND is_active = 1), 0) AS admins,
               COALESCE(SUM(role = 'admin' AND is_active = 1 AND mfa), 0) AS admins_with_mfa
        FROM (
            SELECT u.*, (EXISTS(SELECT 1 FROM user_totp t
                                WHERE t.user_id = u.id AND t.confirmed_at IS NOT NULL)
                         OR EXISTS(SELECT 1 FROM user_passkeys p WHERE p.user_id = u.id)) AS mfa
            FROM users u
        )
        """
    ).fetchone()
    factors = db.execute(
        """
        SELECT (SELECT COUNT(*) FROM user_totp WHERE confirmed_at IS NOT NULL) AS totp_users,
               (SELECT COUNT(*) FROM user_passkeys) AS passkeys,
               (SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > ?)
                 AS active_sessions
        """,
        (_now_iso(),),
    ).fetchone()
    events = {
        row["action"] + ":" + row["outcome"]: int(row["total"])
        for row in db.execute(
            """
            SELECT action, outcome, COUNT(*) AS total FROM audit_events
            WHERE occurred_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
              AND (action LIKE 'auth.%' OR action LIKE 'mfa.%' OR action LIKE 'passkey.%'
                   OR action LIKE 'admin.mfa%' OR action LIKE 'admin.sessions%')
            GROUP BY action, outcome
            """,
            (f"-{days} days",),
        )
    }

    def count(action: str, outcome: str = "success") -> int:
        return events.get(f"{action}:{outcome}", 0)

    return {
        "days": days,
        "users": {k: int(accounts[k]) for k in accounts.keys()},  # noqa: SIM118
        "without_mfa": int(accounts["total"]) - int(accounts["with_mfa"]),
        "totp_users": int(factors["totp_users"]),
        "passkeys": int(factors["passkeys"]),
        "active_sessions": int(factors["active_sessions"]),
        "events": {
            "failed_logins": count("auth.login", "failure"),
            "lockouts": count("auth.lockout", "denied") + count("mfa.lockout", "denied"),
            "failed_mfa": count("mfa.verify", "failure")
            + count("mfa.recovery_code_used", "failure"),
            "new_devices": count("auth.new_device"),
            "recovery_requests": count("auth.password_reset_request")
            + count("auth.password_reset_request", "failure"),
            "password_resets": count("auth.password_reset"),
            "password_changes": count("auth.password_change"),
            "recovery_codes_used": count("mfa.recovery_code_used"),
            "mfa_changes": count("mfa.totp_enabled")
            + count("mfa.totp_disabled")
            + count("passkey.registered")
            + count("passkey.removed")
            + count("admin.mfa_reset"),
        },
    }


def admin_reset_mfa(db: sqlite3.Connection, user_id: str) -> dict[str, int]:
    """Quita todos los segundos factores y códigos de un usuario y cierra sus sesiones."""
    totp = db.execute("DELETE FROM user_totp WHERE user_id = ?", (user_id,)).rowcount
    passkeys = db.execute("DELETE FROM user_passkeys WHERE user_id = ?", (user_id,)).rowcount
    db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
    sessions = db.execute(
        "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
        (_now_iso(), user_id),
    ).rowcount
    return {"totp": totp, "passkeys": passkeys, "sessions_revoked": sessions}


def list_sessions_of(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT id, created_at, last_seen_at, aal, auth_method, user_agent, ip
        FROM sessions WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?
        ORDER BY COALESCE(last_seen_at, created_at) DESC
        """,
        (user_id, _now_iso()),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "created_at": r["created_at"],
            "last_seen_at": r["last_seen_at"],
            "aal": int(r["aal"]),
            "auth_method": r["auth_method"],
            "ip": r["ip"],
            **describe_user_agent(r["user_agent"]),
        }
        for r in rows
    ]


def iam_alert_counts(
    db: sqlite3.Connection, *, window_minutes: int = 15, sensitive_hours: int = 24
) -> dict[str, int]:
    """Cifras para las alertas IAM del Control Center (ADR-0056). Dos consultas agregadas.

    - failures: inicios de sesión y segundos factores fallidos en la ventana corta.
    - lockouts: bloqueos temporales (contraseña o segundo factor) en la ventana corta.
    - recoveries: recuperaciones sensibles en las últimas horas (MFA restablecido por un admin,
      recuperación por consola, uso de códigos de recuperación).
    - admins_without_mfa: administradores activos sin ningún segundo factor.
    """
    row = db.execute(
        """
        SELECT
          COALESCE(SUM(occurred_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                       AND outcome = 'failure'
                       AND action IN ('auth.login', 'mfa.verify', 'mfa.recovery_code_used')), 0)
            AS failures,
          COALESCE(SUM(occurred_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
                       AND action IN ('auth.lockout', 'mfa.lockout')), 0) AS lockouts,
          COALESCE(SUM(outcome = 'success'
                       AND action IN ('admin.mfa_reset', 'admin.cli_recovery',
                                      'mfa.recovery_code_used')), 0) AS recoveries
        FROM audit_events
        WHERE occurred_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
        """,
        (
            f"-{int(window_minutes)} minutes",
            f"-{int(window_minutes)} minutes",
            f"-{int(sensitive_hours)} hours",
        ),
    ).fetchone()
    admins = db.execute(
        """
        SELECT COUNT(*) AS n FROM users u
        WHERE u.role = 'admin' AND u.is_active = 1 AND u.approval_status = 'approved'
          AND NOT EXISTS(SELECT 1 FROM user_totp t
                         WHERE t.user_id = u.id AND t.confirmed_at IS NOT NULL)
          AND NOT EXISTS(SELECT 1 FROM user_passkeys p WHERE p.user_id = u.id)
        """
    ).fetchone()
    return {
        "failures": int(row["failures"]),
        "lockouts": int(row["lockouts"]),
        "recoveries": int(row["recoveries"]),
        "admins_without_mfa": int(admins["n"]),
    }
