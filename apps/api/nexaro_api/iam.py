"""Piezas de IAM compartidas por las rutas (ADR-0056): clave TOTP, cookie de sesión y estado MFA."""

import logging
import threading
from typing import Any

from fastapi.responses import JSONResponse

from nexaro_core.config import Settings
from nexaro_core.identity import SessionInfo, session_mfa_state
from nexaro_core.identity.totp import SecretCipher, decode_key, load_or_create_key_file

logger = logging.getLogger("nexaro.iam")


class TotpKeys:
    """Cifrador de secretos TOTP, creado la primera vez que se necesita.

    Con IAM_TOTP_ENCRYPTION_KEY se usa esa clave. Sin ella (solo fuera de producción; Settings lo
    impide en producción) se usa, o se crea, un archivo 0600 junto a la base de datos."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._cipher: SecretCipher | None = None
        self._lock = threading.Lock()

    def cipher(self) -> SecretCipher:
        with self._lock:
            if self._cipher is None:
                configured = self._settings.iam_totp_encryption_key
                if configured is not None:
                    key = decode_key(configured.get_secret_value())
                else:
                    path = self._settings.totp_key_path
                    logger.warning(
                        "IAM_TOTP_ENCRYPTION_KEY no está definida: se usa %s. Inclúyela en las "
                        "copias de seguridad o define la variable (docs/iam/CONFIGURATION.md).",
                        path,
                    )
                    key = load_or_create_key_file(path)
                self._cipher = SecretCipher(key)
            return self._cipher

    @property
    def source(self) -> str:
        return "env" if self._settings.iam_totp_encryption_key is not None else "file"


def set_session_cookie(response: JSONResponse, settings: Settings, token: str) -> None:
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def mfa_state_of(session: SessionInfo, settings: Settings) -> str:
    return session_mfa_state(
        aal=session.aal,
        role=session.role,
        has_factor=session.has_mfa_factor,
        platform_required=session.platform_mfa_required,
        required_for_admins=settings.iam_mfa_required_for_admins,
    )


MFA_MESSAGES: dict[str, str] = {
    "mfa_required": "Introduce el código de tu segundo factor para continuar.",
    "enrollment_required": (
        "Tu cuenta debe tener verificación en dos pasos. Configúrala para continuar."
    ),
}


def mfa_detail(state: str) -> dict[str, Any]:
    return {"code": state, "message": MFA_MESSAGES[state]}
