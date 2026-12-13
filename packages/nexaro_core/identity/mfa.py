"""MFA (ADR-0056): alta y verificación de TOTP, códigos de recuperación y política.

Operan sobre una conexión abierta; el llamador decide la transacción. Nunca devuelven secretos
salvo en el alta (el secreto, una vez) y al generar códigos (los códigos, una vez).
"""

import hashlib
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass

from nexaro_core.identity.totp import SecretCipher, generate_secret, match_step

RECOVERY_CODE_COUNT = 10
# 16 símbolos de un alfabeto de 32 sin caracteres confundibles = 80 bits: SHA-256 basta.
_RECOVERY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_RECOVERY_LENGTH = 16

MFA_OK = "ok"
MFA_REQUIRED = "mfa_required"  # tiene segundo factor y la sesión aún no lo ha usado
MFA_ENROLLMENT_REQUIRED = "enrollment_required"  # debe tener MFA y aún no lo ha dado de alta


class MfaError(Exception):
    """Operación MFA no permitida en el estado actual (mensaje apto para el usuario)."""


@dataclass(frozen=True)
class MfaStatus:
    totp: bool
    passkeys: int
    recovery_codes: int

    @property
    def has_factor(self) -> bool:
        return self.totp or self.passkeys > 0


def _now() -> int:
    return int(time.time())


def mfa_status(db: sqlite3.Connection, user_id: str) -> MfaStatus:
    row = db.execute(
        """
        SELECT
          EXISTS(SELECT 1 FROM user_totp WHERE user_id = ? AND confirmed_at IS NOT NULL) AS totp,
          (SELECT COUNT(*) FROM user_passkeys WHERE user_id = ?) AS passkeys,
          (SELECT COUNT(*) FROM recovery_codes WHERE user_id = ? AND used_at IS NULL) AS codes
        """,
        (user_id, user_id, user_id),
    ).fetchone()
    return MfaStatus(bool(row["totp"]), int(row["passkeys"]), int(row["codes"]))


def platform_mfa_required(db: sqlite3.Connection) -> bool:
    row = db.execute("SELECT value FROM app_settings WHERE key = 'mfa_required_all'").fetchone()
    return row is not None and row["value"] == "1"


def set_platform_mfa_required(db: sqlite3.Connection, required: bool) -> None:
    db.execute(
        """
        INSERT INTO app_settings (key, value, updated_at)
        VALUES ('mfa_required_all', ?, CURRENT_TIMESTAMP)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
        """,
        ("1" if required else "0",),
    )


def mfa_required_reason(
    *, role: str, has_factor: bool, platform_required: bool, required_for_admins: bool
) -> str | None:
    """Por qué el usuario debe usar MFA (None = no está obligado)."""
    if role == "admin" and required_for_admins:
        return "admin"
    if platform_required:
        return "platform"
    if has_factor:
        return "enrolled"
    return None


def session_mfa_state(
    *, aal: int, role: str, has_factor: bool, platform_required: bool, required_for_admins: bool
) -> str:
    """Estado MFA de una sesión. Se decide siempre en el servidor (nunca con datos del cliente)."""
    if aal >= 2:
        return MFA_OK
    reason = mfa_required_reason(
        role=role,
        has_factor=has_factor,
        platform_required=platform_required,
        required_for_admins=required_for_admins,
    )
    if reason is None:
        return MFA_OK
    return MFA_REQUIRED if has_factor else MFA_ENROLLMENT_REQUIRED


# --- TOTP -----------------------------------------------------------------------------------


def start_totp_enrollment(db: sqlite3.Connection, user_id: str, cipher: SecretCipher) -> str:
    """Empieza (o reinicia) un alta sin confirmar y devuelve el secreto en base32, una vez."""
    existing = db.execute(
        "SELECT confirmed_at FROM user_totp WHERE user_id = ?", (user_id,)
    ).fetchone()
    if existing is not None and existing["confirmed_at"] is not None:
        raise MfaError("Ya tienes una aplicación autenticadora activa. Desactívala antes.")
    secret = generate_secret()
    db.execute(
        """
        INSERT INTO user_totp (user_id, secret_enc, confirmed_at, last_used_step, created_at)
        VALUES (?, ?, NULL, 0, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            secret_enc = excluded.secret_enc, last_used_step = 0, created_at = excluded.created_at
        """,
        (user_id, cipher.encrypt(user_id, secret), _now()),
    )
    return secret


def _check_totp(
    db: sqlite3.Connection,
    user_id: str,
    cipher: SecretCipher,
    code: str,
    *,
    confirmed: bool,
    now: float | None = None,
) -> bool:
    row = db.execute(
        "SELECT secret_enc, last_used_step, confirmed_at FROM user_totp WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None or (row["confirmed_at"] is not None) != confirmed:
        return False
    secret = cipher.decrypt(user_id, row["secret_enc"])
    step = match_step(secret, code, last_used_step=int(row["last_used_step"]), now=now)
    if step is None:
        return False
    # Condición en el UPDATE: dos peticiones simultáneas con el mismo código no pasan las dos.
    cursor = db.execute(
        "UPDATE user_totp SET last_used_step = ? WHERE user_id = ? AND last_used_step < ?",
        (step, user_id, step),
    )
    return cursor.rowcount == 1


def confirm_totp(
    db: sqlite3.Connection, user_id: str, cipher: SecretCipher, code: str, now: float | None = None
) -> bool:
    """Activa el TOTP si el primer código es correcto."""
    if not _check_totp(db, user_id, cipher, code, confirmed=False, now=now):
        return False
    db.execute("UPDATE user_totp SET confirmed_at = ? WHERE user_id = ?", (_now(), user_id))
    return True


def verify_totp(
    db: sqlite3.Connection, user_id: str, cipher: SecretCipher, code: str, now: float | None = None
) -> bool:
    return _check_totp(db, user_id, cipher, code, confirmed=True, now=now)


def disable_totp(db: sqlite3.Connection, user_id: str) -> bool:
    return db.execute("DELETE FROM user_totp WHERE user_id = ?", (user_id,)).rowcount == 1


# --- Códigos de recuperación ----------------------------------------------------------------


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def _hash_code(code: str) -> str:
    return hashlib.sha256(normalize_recovery_code(code).encode("ascii", "ignore")).hexdigest()


def generate_recovery_codes(db: sqlite3.Connection, user_id: str) -> list[str]:
    """Sustituye los códigos anteriores por RECOVERY_CODE_COUNT nuevos (se muestran una vez)."""
    db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
    codes = []
    now = _now()
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(_RECOVERY_LENGTH))
        codes.append("-".join(raw[i : i + 4] for i in range(0, _RECOVERY_LENGTH, 4)))
        db.execute(
            "INSERT INTO recovery_codes (id, user_id, code_hash, created_at) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), user_id, _hash_code(raw), now),
        )
    return codes


def use_recovery_code(db: sqlite3.Connection, user_id: str, code: str) -> bool:
    """Consume un código válido y sin usar. La condición del UPDATE impide el doble uso."""
    if len(normalize_recovery_code(code)) != _RECOVERY_LENGTH:
        return False
    cursor = db.execute(
        """
        UPDATE recovery_codes SET used_at = ?
        WHERE user_id = ? AND code_hash = ? AND used_at IS NULL
        """,
        (_now(), user_id, _hash_code(code)),
    )
    return cursor.rowcount == 1


def delete_recovery_codes(db: sqlite3.Connection, user_id: str) -> None:
    db.execute("DELETE FROM recovery_codes WHERE user_id = ?", (user_id,))
