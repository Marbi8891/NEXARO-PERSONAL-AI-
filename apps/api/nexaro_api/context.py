from dataclasses import dataclass, field

from ai_gateway.providers.base import ChatProvider
from code_validation.sandbox import SandboxClient
from nexaro_api.code_validation import CodeValidationJobs
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.observability import CodeValidationMetrics, RequestMetrics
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
    # Code Validation Engine (ADR-0041): métricas, trabajos en curso y sandbox (None: sin runner).
    code_metrics: CodeValidationMetrics = field(default_factory=CodeValidationMetrics)
    code_jobs: CodeValidationJobs = field(default_factory=CodeValidationJobs)
    sandbox: SandboxClient | None = None
