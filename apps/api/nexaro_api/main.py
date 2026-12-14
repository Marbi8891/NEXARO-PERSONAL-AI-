import asyncio
import contextlib
import logging
import mimetypes
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ai_gateway.model_catalog import load_quality
from ai_gateway.providers.base import ChatProvider
from ai_gateway.router import ROUTER_TASKS, Weights
from nexaro_api.agent_orchestration import Orchestration
from nexaro_api.agent_tools import handlers as tool_handlers
from nexaro_api.bootstrap import migrate
from nexaro_api.context import AppContext
from nexaro_api.control import logbuffer
from nexaro_api.control.monitor import Monitor
from nexaro_api.factory_audit import AuditService, executor_runner, github_fetch
from nexaro_api.gateway import build_gateway
from nexaro_api.iam import TotpKeys, build_mail_sender
from nexaro_api.limits import BodyLimitMiddleware
from nexaro_api.request_context import RequestContextMiddleware
from nexaro_api.routers import (
    admin,
    admin_mcp,
    agent_approvals,
    agent_executions,
    agent_runs,
    agent_tools,
    agent_workspaces,
    agents,
    api_keys,
    auth,
    capabilities,
    career,
    chat,
    control,
    dashboard,
    datalab,
    documents,
    expenses,
    factory,
    factory_audit,
    feedback,
    files,
    health,
    knowledge,
    learning,
    mfa,
    obsidian,
    org_agents,
    organizations,
    passkeys,
    projects,
    prompts,
    reasoning,
    security,
    writing,
)
from nexaro_core.config import Settings, get_settings
from nexaro_core.database import Database
from nexaro_core.observability import RequestMetrics, configure_logging, request_id_var
from nexaro_core.security import ConcurrencyGuard, RateLimiter
from products.agent_runtime.mcp import parse_servers
from products.agent_runtime.runner import Runner
from products.personal_ai.knowledge import Knowledge
from products.personal_ai.service import PersonalAIService

logger = logging.getLogger("nexaro")

mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("font/woff2", ".woff2")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
HSTS = "max-age=31536000; includeSubDomains"

# El frontend no usa scripts ni estilos en línea (lo verifica tests/security).
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self' data:; manifest-src 'self'; worker-src 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)
# Swagger UI necesita recursos externos y scripts en línea: solo fuera de producción.
CSP_EXEMPT_PATHS = ("/docs", "/redoc", "/openapi.json")
# CSRF (ADR-0040): toda petición que cambia estado en /api/ con la cookie de sesión debe traer un
# Origin permitido. Las rutas también lo comprueban (`validate_origin`); este filtro global es la
# segunda capa, para que una ruta nueva que lo olvide no quede expuesta. /api/v1 se autentica con
# clave de API (Bearer, sin cookies): no es atacable por CSRF y no lleva Origin.
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ORIGIN_EXEMPT_PREFIXES = ("/api/v1/",)


def create_app(
    settings: Settings | None = None, *, chat_provider: ChatProvider | None = None
) -> FastAPI:
    """Fábrica de la aplicación. Sin efectos al importar el módulo."""
    settings = settings or get_settings()
    mcp_servers = parse_servers(settings.mcp_servers)  # configuración no válida: no arranca
    database = Database(settings.database_path)
    if chat_provider is None:
        gateway = build_gateway(settings, database)
        provider: ChatProvider = gateway
        model = gateway.model
    else:  # inyectado (tests): sin política ni registro de uso
        provider, model = chat_provider, settings.ollama_model
    ctx = AppContext(
        settings=settings,
        database=database,
        limiter=RateLimiter(
            settings.login_max_attempts,
            settings.login_window_seconds,
            settings.login_max_tracked_keys,
        ),
        ip_limiter=RateLimiter(
            settings.login_ip_max_attempts or settings.login_max_attempts,
            settings.login_window_seconds,
            settings.login_max_tracked_keys,
        ),
        chat_limiter=RateLimiter(
            settings.chat_requests_per_minute, 60, settings.login_max_tracked_keys
        ),
        chat_guard=ConcurrencyGuard(
            settings.chat_max_concurrent,
            settings.chat_max_concurrent_per_user,
            settings.ai_timeout_seconds + 30,
        ),
        key_limiter=RateLimiter(
            settings.api_key_requests_per_minute, 60, settings.login_max_tracked_keys
        ),
        obsidian_limiter=RateLimiter(
            settings.obsidian_requests_per_minute, 60, settings.login_max_tracked_keys
        ),
        provider=provider,
        personal_ai=PersonalAIService(
            database,
            provider,
            model,
            # Embeddings solo si el proveedor sabe hacerlos en local (Gateway → Ollama, ADR-0058).
            knowledge=Knowledge(
                database, getattr(provider, "embed", None), settings.embedding_model
            ),
            output_tokens={
                "short": settings.output_tokens_short,
                "default": settings.output_tokens_default,
                "code": settings.output_tokens_code,
            },
            history_max_chars=settings.chat_history_max_chars,
            input_max_chars=settings.ai_max_input_chars,
            attachment_max_chars=settings.chat_attachment_max_chars,
            router_overrides={
                task: value.strip()
                for task in ROUTER_TASKS
                if (value := getattr(settings, f"router_model_{task}", "")).strip()
            },
            router_weights=Weights.parse(settings.router_weights)
            if settings.router_weights
            else None,
            router_threshold=settings.router_confidence_threshold,
            router_max_params_b=settings.router_max_params_b,
            router_quality=load_quality(settings.router_quality_file),
        ),
        metrics=RequestMetrics(),
        totp_keys=TotpKeys(settings),
        mail=build_mail_sender(settings),
        control_limiter=RateLimiter(
            settings.control_requests_per_minute, 60, settings.login_max_tracked_keys
        ),
    )
    control_monitor = Monitor(ctx)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, settings.log_format)
        logbuffer.install(settings.control_log_buffer)  # tras configure_logging (lo reinicia)
        database.ensure_parent()
        try:
            migrate(database)
        except Exception:
            # No se arranca con un esquema a medias ni se silencia el fallo.
            logger.exception("Fallo en la migración; se aborta el arranque")
            raise
        monitor_task = None
        if settings.control_sample_seconds > 0:
            monitor_task = asyncio.create_task(
                control_monitor.run(settings.control_sample_seconds), name="control-monitor"
            )
        runs_task = None
        if settings.agent_runs_enabled:
            runner = Runner(
                database,
                # Herramientas (M6), orquestador (M3) y auditoría de la Fábrica (F1).
                handlers=tool_handlers(
                    database,
                    mcp_servers,
                    extra={
                        **AuditService(
                            database,
                            settings.workspace_root,
                            github_fetch,
                            executor_runner(settings),
                        ).handlers(),
                        **Orchestration(
                            database, provider, model, settings.output_tokens_default
                        ).handlers(),
                    },
                ),
                lease_seconds=settings.agent_runs_lease_seconds,
                poll_seconds=settings.agent_runs_poll_seconds,
            )
            runs_task = asyncio.create_task(runner.run(), name="agent-runs")
        yield
        if runs_task is not None:
            runs_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await runs_task
        if monitor_task is not None:
            monitor_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await monitor_task
        close = getattr(provider, "aclose", None)
        if close is not None:  # cierra el cliente HTTP único hacia Ollama
            await close()

    production = settings.environment == "production"
    docs_enabled = (
        settings.api_docs
        if settings.api_docs is not None
        else settings.environment == "development"
    ) and not production
    app = FastAPI(
        title="NEXARO",
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.ctx = ctx
    app.state.control_monitor = control_monitor

    # Definido antes que `security_headers`: queda por dentro, así su 403 también lleva cabeceras.
    @app.middleware("http")
    async def require_allowed_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if (
            request.method in UNSAFE_METHODS
            and path.startswith("/api/")
            and not path.startswith(ORIGIN_EXEMPT_PREFIXES)
            and request.headers.get("origin") not in settings.allowed_origins
        ):
            return JSONResponse({"detail": "Origen no permitido"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if not request.url.path.startswith(CSP_EXEMPT_PATHS):
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if settings.cookie_secure:  # HTTPS (producción): el navegador no vuelve a usar HTTP
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        if request.url.path.startswith("/api/"):  # respuestas autenticadas: nada de caché
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            # Interfaz: el navegador revalida siempre (ETag -> 304, barato). Sin esto aplica caché
            # heurística y tras actualizar NEXARO seguiría usando CSS/JS antiguos durante horas.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.add_middleware(
        BodyLimitMiddleware,
        max_bytes=settings.max_body_bytes,
        overrides={("POST", "/api/files"): max(settings.max_body_bytes, settings.file_max_bytes)},
    )
    # El último añadido es el más externo: mide también los 413 del límite de cuerpo.
    app.add_middleware(RequestContextMiddleware, metrics=ctx.metrics)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # Corre fuera del middleware de contexto: el id viaja en el scope, no en el contextvar.
        request_id = request.scope.get("nexaro_request_id")
        token = request_id_var.set(request_id)
        try:
            logger.error(
                "unhandled_exception",
                exc_info=exc,
                extra={"fields": {"method": request.method, "path": request.url.path}},
            )
        finally:
            request_id_var.reset(token)
        return JSONResponse(
            {"detail": "Error interno", "request_id": request_id},
            status_code=500,
            headers={"X-Request-ID": request_id or ""},
        )

    for module in (
        auth,
        mfa,
        passkeys,
        admin,
        admin_mcp,
        api_keys,
        chat,
        agents,
        agent_workspaces,
        control,
        agent_approvals,
        agent_executions,
        agent_runs,
        agent_tools,
        factory_audit,
        dashboard,
        documents,
        expenses,
        feedback,
        knowledge,
        health,
        organizations,
        obsidian,
        org_agents,
        projects,
        prompts,
        datalab,
        files,
        writing,
        learning,
        reasoning,
        security,
        factory,
        career,
        capabilities,
    ):
        app.include_router(module.router)
    app.include_router(prompts.catalogue_router)

    if settings.frontend_path.is_dir():
        app.mount("/", StaticFiles(directory=settings.frontend_path, html=True), name="frontend")

    return app
