"""Passkeys (WebAuthn / FIDO2) con `py_webauthn` (ADR-0056).

- Registro: credencial residente (sirve para entrar sin contraseña) y verificación de usuario
  obligatoria (PIN, huella, Windows Hello, Touch ID). Sin atestación: no se exige un fabricante.
- Autenticación: con `user_id` es segundo factor tras la contraseña; sin él, acceso sin
  contraseña con una credencial descubrible.
- Cada reto es de un solo uso, caduca en 5 minutos y va ligado al propósito y, si lo hay, al
  usuario. El origen y el RP ID los comprueba la biblioteca: una passkey no sirve en un dominio
  de phishing.
"""

import base64
import json
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import (
    InvalidAuthenticationResponse,
    InvalidCBORData,
    InvalidJSONStructure,
    InvalidRegistrationResponse,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

CHALLENGE_TTL_SECONDS = 300
MAX_PASSKEYS_PER_USER = 20
_ERRORS = (
    InvalidRegistrationResponse,
    InvalidAuthenticationResponse,
    InvalidJSONStructure,
    InvalidCBORData,
    ValueError,
    KeyError,
    TypeError,
)


class PasskeyError(Exception):
    """La operación con la passkey no es válida (mensaje genérico apto para el usuario)."""


@dataclass(frozen=True)
class RelyingParty:
    rp_id: str
    name: str
    origins: tuple[str, ...]


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _from_b64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _new_challenge(db: sqlite3.Connection, user_id: str | None, purpose: str) -> tuple[str, bytes]:
    now = int(time.time())
    db.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now - 3600,))
    challenge = secrets.token_bytes(32)
    challenge_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO webauthn_challenges (id, user_id, purpose, challenge, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (challenge_id, user_id, purpose, _b64url(challenge), now, now + CHALLENGE_TTL_SECONDS),
    )
    return challenge_id, challenge


def _consume_challenge(
    db: sqlite3.Connection, challenge_id: str, purpose: str, user_id: str | None
) -> bytes:
    """Gasta el reto (un solo uso). Con `user_id`, el reto debe ser de ese usuario."""
    now = int(time.time())
    row = db.execute(
        "SELECT user_id, challenge FROM webauthn_challenges WHERE id = ? AND purpose = ?",
        (challenge_id, purpose),
    ).fetchone()
    if row is None or row["user_id"] != user_id:
        raise PasskeyError("El reto no es válido")
    cursor = db.execute(
        """
        UPDATE webauthn_challenges SET used_at = ?
        WHERE id = ? AND used_at IS NULL AND expires_at > ?
        """,
        (now, challenge_id, now),
    )
    if cursor.rowcount != 1:
        raise PasskeyError("El reto ha caducado o ya se ha usado")
    return _from_b64url(row["challenge"])


def _credentials_of(db: sqlite3.Connection, user_id: str) -> list[PublicKeyCredentialDescriptor]:
    rows = db.execute("SELECT credential_id FROM user_passkeys WHERE user_id = ?", (user_id,))
    return [PublicKeyCredentialDescriptor(id=_from_b64url(r["credential_id"])) for r in rows]


def registration_options(
    db: sqlite3.Connection, rp: RelyingParty, *, user_id: str, email: str
) -> tuple[str, dict[str, Any]]:
    """Opciones para `navigator.credentials.create()` y el id del reto que hay que devolver."""
    existing = _credentials_of(db, user_id)
    if len(existing) >= MAX_PASSKEYS_PER_USER:
        raise PasskeyError(f"Como máximo {MAX_PASSKEYS_PER_USER} passkeys por cuenta")
    challenge_id, challenge = _new_challenge(db, user_id, "register")
    options = generate_registration_options(
        rp_id=rp.rp_id,
        rp_name=rp.name,
        user_id=user_id.encode("utf-8"),
        user_name=email,
        user_display_name=email,
        challenge=challenge,
        timeout=CHALLENGE_TTL_SECONDS * 1000,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=existing,  # no registrar dos veces el mismo autenticador
    )
    return challenge_id, json.loads(options_to_json(options))


def finish_registration(
    db: sqlite3.Connection,
    rp: RelyingParty,
    *,
    user_id: str,
    challenge_id: str,
    credential: dict[str, Any],
    name: str,
) -> dict[str, Any]:
    challenge = _consume_challenge(db, challenge_id, "register", user_id)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp.rp_id,
            expected_origin=list(rp.origins),
            require_user_verification=True,
        )
    except _ERRORS as exc:
        raise PasskeyError("No se ha podido verificar la passkey") from exc
    credential_id = _b64url(verified.credential_id)
    if db.execute(
        "SELECT 1 FROM user_passkeys WHERE credential_id = ?", (credential_id,)
    ).fetchone():
        raise PasskeyError("Esta passkey ya está registrada")
    transports = credential.get("response", {}).get("transports") or []
    passkey = {
        "id": str(uuid.uuid4()),
        "name": (name.strip() or "Passkey")[:80],
        "created_at": int(time.time()),
        "backed_up": verified.credential_backed_up,
        "aaguid": verified.aaguid,
    }
    db.execute(
        """
        INSERT INTO user_passkeys (id, user_id, credential_id, public_key, sign_count, transports,
                                   aaguid, name, backed_up, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            passkey["id"],
            user_id,
            credential_id,
            verified.credential_public_key,
            verified.sign_count,
            ",".join(str(t) for t in transports if isinstance(t, str))[:200],
            verified.aaguid[:64],
            passkey["name"],
            1 if verified.credential_backed_up else 0,
            passkey["created_at"],
        ),
    )
    return passkey


def authentication_options(
    db: sqlite3.Connection, rp: RelyingParty, *, user_id: str | None
) -> tuple[str, dict[str, Any]]:
    """Con `user_id`: segundo factor (solo sus passkeys). Sin él: acceso sin contraseña."""
    allow = _credentials_of(db, user_id) if user_id else []
    if user_id and not allow:
        raise PasskeyError("No tienes passkeys registradas")
    challenge_id, challenge = _new_challenge(db, user_id, "authenticate")
    options = generate_authentication_options(
        rp_id=rp.rp_id,
        challenge=challenge,
        timeout=CHALLENGE_TTL_SECONDS * 1000,
        allow_credentials=allow,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return challenge_id, json.loads(options_to_json(options))


def finish_authentication(
    db: sqlite3.Connection,
    rp: RelyingParty,
    *,
    challenge_id: str,
    credential: dict[str, Any],
    user_id: str | None,
) -> str:
    """Verifica la aserción y devuelve el `user_id` dueño de la passkey."""
    challenge = _consume_challenge(db, challenge_id, "authenticate", user_id)
    raw_id = credential.get("rawId") or credential.get("id")
    if not isinstance(raw_id, str) or len(raw_id) > 1400:
        raise PasskeyError("No se ha podido verificar la passkey")
    row = db.execute(
        """
        SELECT user_passkeys.id, user_passkeys.user_id, public_key, sign_count
        FROM user_passkeys JOIN users ON users.id = user_passkeys.user_id
        WHERE credential_id = ? AND users.is_active = 1 AND users.approval_status = 'approved'
        """,
        (raw_id.rstrip("="),),
    ).fetchone()
    if row is None or (user_id is not None and row["user_id"] != user_id):
        raise PasskeyError("No se ha podido verificar la passkey")
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=rp.rp_id,
            expected_origin=list(rp.origins),
            credential_public_key=row["public_key"],
            credential_current_sign_count=int(row["sign_count"]),
            require_user_verification=True,
        )
    except _ERRORS as exc:
        raise PasskeyError("No se ha podido verificar la passkey") from exc
    # La comprobación de contador (clon de autenticador) la hace la biblioteca.
    db.execute(
        "UPDATE user_passkeys SET sign_count = ?, last_used_at = ?, backed_up = ? WHERE id = ?",
        (
            verified.new_sign_count,
            int(time.time()),
            1 if verified.credential_backed_up else 0,
            row["id"],
        ),
    )
    return str(row["user_id"])


def list_passkeys(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT id, name, created_at, last_used_at, backed_up, aaguid
        FROM user_passkeys WHERE user_id = ? ORDER BY created_at
        """,
        (user_id,),
    ).fetchall()
    return [{**dict(r), "backed_up": bool(r["backed_up"])} for r in rows]


def delete_passkey(db: sqlite3.Connection, user_id: str, passkey_id: str) -> bool:
    cursor = db.execute(
        "DELETE FROM user_passkeys WHERE id = ? AND user_id = ?", (passkey_id, user_id)
    )
    return cursor.rowcount == 1
