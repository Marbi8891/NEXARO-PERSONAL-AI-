"""Envío de correo intercambiable (ADR-0056): desactivado, a disco (desarrollo) o SMTP.

Solo biblioteca estándar. Quien llama decide cuándo enviar (en segundo plano en las rutas que no
deben revelar por el tiempo de respuesta si una cuenta existe).
"""

import logging
import smtplib
import ssl
import time
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from typing import Protocol

logger = logging.getLogger("nexaro.mail")


class MailSender(Protocol):
    enabled: bool

    def send(self, to: str, subject: str, body: str) -> None: ...


def _message(sender: str, to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain="nexaro.local")
    message.set_content(body)
    return message


class DisabledMailSender:
    enabled = False

    def send(self, to: str, subject: str, body: str) -> None:
        logger.info("mail_disabled", extra={"fields": {"subject": subject}})


@dataclass
class FileMailSender:
    """Desarrollo: cada correo es un .eml en `outbox` (permisos 0600). Nunca en producción."""

    outbox: Path
    sender: str = "NEXARO <no-reply@nexaro.local>"
    enabled: bool = True

    def send(self, to: str, subject: str, body: str) -> None:
        self.outbox.mkdir(parents=True, exist_ok=True)
        # Prefijo con la hora en ns: el orden de los archivos es el orden de envío.
        path = self.outbox / f"{time.time_ns():020d}-{uuid.uuid4().hex[:8]}.eml"
        path.write_bytes(bytes(_message(self.sender, to, subject, body)))
        path.chmod(0o600)


@dataclass
class SmtpMailSender:
    host: str
    port: int
    sender: str
    username: str | None = None
    password: str | None = None
    starttls: bool = True
    timeout: float = 15.0
    enabled: bool = True

    def send(self, to: str, subject: str, body: str) -> None:
        context = ssl.create_default_context()
        if self.port == 465:
            client: smtplib.SMTP = smtplib.SMTP_SSL(
                self.host, self.port, timeout=self.timeout, context=context
            )
        else:
            client = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
        with client:
            if self.port != 465 and self.starttls:
                client.starttls(context=context)
            if self.username and self.password:
                client.login(self.username, self.password)
            client.send_message(_message(self.sender, to, subject, body))


def send_quietly(sender: MailSender, to: str, subject: str, body: str) -> None:
    """Envía sin propagar errores (se ejecuta en segundo plano): el fallo queda en el log."""
    try:
        sender.send(to, subject, body)
    except Exception:
        logger.exception("mail_send_failed", extra={"fields": {"subject": subject}})
