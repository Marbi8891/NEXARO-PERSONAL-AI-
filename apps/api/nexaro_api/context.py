from dataclasses import dataclass, field

from ai_gateway.providers.base import ChatProvider
from nexaro_api.iam import TotpKeys
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.mail import MailSender
from nexaro_core.observability import RequestMetrics
from nexaro_core.security import ConcurrencyGuard, RateLimiter
from products.personal_ai.service import PersonalAIService


@dataclass(frozen=True)
class AppContext:
    """Dependencias ensambladas una vez por aplicación (sin estado global de módulo)."""

    settings: Settings
    database: Database
    limiter: RateLimiter
    key_limiter: RateLimiter  # peticiones por clave de API y minuto
    ip_limiter: RateLimiter  # intentos de login por IP (umbral propio)
    chat_limiter: RateLimiter  # peticiones al modelo por usuario y minuto
    chat_guard: ConcurrencyGuard  # generaciones simultáneas
    obsidian_limiter: RateLimiter  # lecturas del Vault por usuario y minuto
    provider: ChatProvider
    personal_ai: PersonalAIService
    metrics: RequestMetrics  # peticiones, latencia y errores recientes (panel de operaciones)
    totp_keys: TotpKeys  # cifrador de secretos TOTP (ADR-0056)
    mail: MailSender  # avisos y recuperación por correo (ADR-0056)
    # Control Center: peticiones por administrador y minuto (las de solo lectura también, para que
    # una pestaña con refresco automático mal configurado no sature el backend).
    control_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(120, 60, 1000))
