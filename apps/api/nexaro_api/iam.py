"""Piezas de IAM compartidas por las rutas (ADR-0056): clave TOTP, cookie de sesión y estado MFA."""

import hashlib
import logging
import threading
from typing import Any

import httpx
from fastapi import BackgroundTasks, HTTPException
from fastapi.responses import JSONResponse

from nexaro_core.config import Settings
from nexaro_core.identity import SessionInfo, session_mfa_state
from nexaro_core.identity.totp import SecretCipher, decode_key, load_or_create_key_file
from nexaro_core.mail import (
    DisabledMailSender,
    FileMailSender,
    MailSender,
    SmtpMailSender,
    send_quietly,
)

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


def build_mail_sender(settings: Settings) -> MailSender:
    if settings.iam_mail_backend == "file":
        if settings.environment == "production":
            logger.warning("IAM_MAIL_BACKEND=file en producción: los correos se quedan en disco")
        return FileMailSender(settings.mail_outbox)
    if settings.iam_mail_backend == "smtp":
        return SmtpMailSender(
            host=settings.smtp_host or "",
            port=settings.smtp_port,
            sender=settings.smtp_from or "",
            username=settings.smtp_username,
            password=settings.smtp_password.get_secret_value() if settings.smtp_password else None,
            starttls=settings.smtp_starttls,
        )
    return DisabledMailSender()


def notify(
    mail: MailSender, background: BackgroundTasks, to: str, subject: str, lines: list[str]
) -> None:
    """Aviso de seguridad por correo, en segundo plano. Sin datos sensibles en el texto."""
    if not mail.enabled:
        return
    body = "\n".join(
        [
            *lines,
            "",
            "Si no has sido tú, cambia tu contraseña y revisa Ajustes → Seguridad en NEXARO.",
            "Este mensaje es automático.",
        ]
    )
    background.add_task(send_quietly, mail, to, f"NEXARO · {subject}", body)


HIBP_RANGE_URL = "https://api.pwnedpasswords.com/range/"


def ensure_not_breached(settings: Settings, password: str) -> None:
    """Have I Been Pwned por k-anonimato: solo salen los 5 primeros caracteres del SHA-1.

    Opcional (IAM_PASSWORD_BREACH_CHECK). Si el servicio no responde se deja pasar (el resto de la
    política ya se ha aplicado) y queda constancia en el log: NEXARO no depende de Internet."""
    if not settings.iam_password_breach_check:
        return
    digest = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    try:
        response = httpx.get(HIBP_RANGE_URL + prefix, headers={"Add-Padding": "true"}, timeout=3.0)
        response.raise_for_status()
    except httpx.HTTPError:
        logger.warning("No se ha podido consultar Have I Been Pwned; se omite la comprobación")
        return
    for line in response.text.splitlines():
        candidate, _, count = line.partition(":")
        if candidate.strip() == suffix and count.strip() not in ("", "0"):
            raise HTTPException(
                status_code=400,
                detail="Esa contraseña aparece en filtraciones públicas. Elige otra.",
            )
