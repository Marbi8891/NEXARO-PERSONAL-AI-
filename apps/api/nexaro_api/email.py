"""Envío de correo transaccional mediante SMTP configurable.

No conserva credenciales ni tokens. La llamada es síncrona y se ejecuta desde endpoints
síncronos de FastAPI, que delega el trabajo bloqueante al threadpool.
"""


import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from html import escape

from nexaro_core.config import Settings


def send_password_reset_email(settings: Settings, recipient: str, reset_url: str) -> None:
    """Envía un enlace de recuperación. Lanza errores SMTP para que la ruta los registre."""
    if not settings.smtp_host or not settings.smtp_from_email or not settings.app_base_url:
        raise RuntimeError("SMTP no está configurado completamente")

    message = EmailMessage()
    message["Subject"] = "Restablecer contraseña de NEXARO"
    message["From"] = formataddr((settings.smtp_from_name, settings.smtp_from_email))
    message["To"] = recipient
    message.set_content(
        "Hemos recibido una solicitud para restablecer tu contraseña de NEXARO.\n\n"
        f"Abre este enlace antes de 15 minutos: {reset_url}\n\n"
        "Si no has solicitado el cambio, ignora este mensaje."
    )
    message.add_alternative(
        (
            "<p>Hemos recibido una solicitud para restablecer tu contraseña de NEXARO.</p>"
            f'<p><a href="{escape(reset_url, quote=True)}">Crear una contraseña nueva</a></p>'
            "<p>El enlace caduca en 15 minutos. Si no has solicitado el cambio, "
            "ignora este mensaje.</p>"
        ),
        subtype="html",
    )

    context = ssl.create_default_context()
    if settings.smtp_security == "ssl":
        with smtplib.SMTP_SSL(
            settings.smtp_host,
            settings.smtp_port,
            timeout=settings.smtp_timeout_seconds,
            context=context,
        ) as server:
            _authenticate_and_send(server, settings, message)
        return

    with smtplib.SMTP(
        settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
    ) as server:
        server.ehlo()
        if settings.smtp_security == "starttls":
            server.starttls(context=context)
            server.ehlo()
        _authenticate_and_send(server, settings, message)


def _authenticate_and_send(server: smtplib.SMTP, settings: Settings, message: EmailMessage) -> None:
    if settings.smtp_username:
        server.login(settings.smtp_username, settings.smtp_password.get_secret_value())
    server.send_message(message)
