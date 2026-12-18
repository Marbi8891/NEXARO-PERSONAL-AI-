"""Configuración centralizada y validada. Única fuente de lectura de variables de entorno."""

import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

KNOWN_PROVIDERS = frozenset({"ollama", "colibri", "bedrock", "sagemaker"})
CLOUD_PROVIDERS = frozenset({"bedrock", "sagemaker"})
DEFAULT_ORIGINS = frozenset({"http://127.0.0.1:8001", "http://localhost:8001"})
# Destinos admitidos para un proveedor LOCAL (Colibrì, ADR-0061): la máquina, la red privada o un
# servicio de Compose. Un nombre público haría salir los prompts sin pasar por la política de nube.
_LOCAL_HOST_SUFFIXES = (".internal", ".local", ".home.arpa")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale y similares: red privada del usuario


def local_base_url_error(url: str) -> str | None:
    """Motivo por el que `url` no sirve como URL base de un proveedor local; None si sirve.

    Solo http(s), sin credenciales, consulta ni fragmento, sin ruta, y un host local: loopback,
    IP privada, enlace local o CGNAT, `localhost`, un nombre de un solo nivel (servicio de Compose)
    o terminado en .internal/.local/.home.arpa. Comprueba el texto, no la resolución DNS: quien
    controla el DNS de la red local puede apuntar un nombre a otra IP (riesgo documentado).
    """
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return "no es una URL válida"
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "debe ser http:// o https:// con un host"
    if parts.username is not None or parts.password is not None:
        return "no puede llevar usuario ni contraseña"
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        return "solo puede tener esquema, host y puerto"
    if port == 0:
        return "el puerto no es válido"
    host = parts.hostname.lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host == "localhost" or "." not in host or host.endswith(_LOCAL_HOST_SUFFIXES):
            return None
        return "el host debe ser local (loopback, red privada o servicio de Compose)"
    if address.is_unspecified or address.is_multicast:
        return "el host no es una dirección de destino"
    if (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or (address.version == 4 and address in _CGNAT)
    ):
        return None
    return "la IP debe ser local (loopback, red privada o enlace local)"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True, frozen=True)

    environment: Literal["development", "staging", "production"] = Field(
        default="development", alias="NEXARO_ENV"
    )
    database_path: Path = Field(default=Path("/data/nexaro.db"), alias="DATABASE_PATH")
    frontend_path: Path = Field(default=Path("/app/frontend"), alias="FRONTEND_PATH")

    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="qwen2.5:3b", alias="OLLAMA_MODEL")
    # Rendimiento de Ollama. num_ctx debe ser constante entre peticiones
    # (si cambia, Ollama recarga el modelo).
    ollama_keep_alive: str = Field(default="30m", alias="OLLAMA_KEEP_ALIVE")
    ollama_num_ctx: int | None = Field(default=4096, gt=0, alias="OLLAMA_NUM_CTX")
    ollama_num_thread: int | None = Field(default=None, gt=0, alias="OLLAMA_NUM_THREAD")
    # NEXARO Knowledge (ADR-0058): modelo de embeddings local de Ollama para la búsqueda híbrida.
    # Vacío = solo BM25. Debe estar instalado (`ollama pull <modelo>`); cambiarlo obliga a
    # reindexar (los vectores de otro modelo se ignoran).
    embedding_model: str = Field(default="", max_length=200, alias="EMBEDDING_MODEL")
    # Tope de tokens de salida según el tipo de consulta (heurística sin medir; ver ADR-0014).
    output_tokens_short: int = Field(default=512, gt=0, alias="OUTPUT_TOKENS_SHORT")
    output_tokens_default: int = Field(default=1024, gt=0, alias="OUTPUT_TOKENS_DEFAULT")
    output_tokens_code: int = Field(default=2048, gt=0, alias="OUTPUT_TOKENS_CODE")
    chat_history_max_chars: int = Field(default=8000, gt=0, alias="CHAT_HISTORY_MAX_CHARS")
    # Texto de los adjuntos de un mensaje que va al modelo (ADR-0030). Además se recorta para no
    # pasar de AI_MAX_INPUT_CHARS con el prompt, el historial y el mensaje.
    chat_attachment_max_chars: int = Field(default=12_000, gt=0, alias="CHAT_ATTACHMENT_MAX_CHARS")
    # NEXARO Router (ADR-0032, ADR-0049): modelo exacto preferido por temática. Vacío = lo decide
    # la puntuación del router. Solo se usa si está instalado en el proveedor.
    router_model_cybersecurity: str = Field(default="", alias="NEXARO_ROUTER_MODEL_CYBERSECURITY")
    router_model_coding: str = Field(default="", alias="NEXARO_ROUTER_MODEL_CODING")
    router_model_data: str = Field(default="", alias="NEXARO_ROUTER_MODEL_DATA")
    router_model_science: str = Field(default="", alias="NEXARO_ROUTER_MODEL_SCIENCE")
    router_model_research: str = Field(default="", alias="NEXARO_ROUTER_MODEL_RESEARCH")
    router_model_writing: str = Field(default="", alias="NEXARO_ROUTER_MODEL_WRITING")
    router_model_reasoning: str = Field(default="", alias="NEXARO_ROUTER_MODEL_REASONING")
    router_model_general: str = Field(default="", alias="NEXARO_ROUTER_MODEL_GENERAL")
    # Pesos de la puntuación («topic=1,quality=0.5,latency=0.2,memory=0.05,cost=0.1,switch=0.2»).
    # Vacío = los de packages/ai_gateway/router_rules.json.
    router_weights: str = Field(default="", alias="NEXARO_ROUTER_WEIGHTS")
    # Confianza mínima de la clasificación; por debajo, el mensaje se trata como ambiguo.
    router_confidence_threshold: float | None = Field(
        default=None, ge=0, le=1, alias="NEXARO_ROUTER_CONFIDENCE_THRESHOLD"
    )
    # Tamaño máximo (miles de millones de parámetros) que el router elige por su cuenta.
    router_max_params_b: float | None = Field(
        default=None, gt=0, le=1000, alias="NEXARO_ROUTER_MAX_PARAMS_B"
    )
    # Calidad medida por benchmarks internos: JSON {"modelo": {"temática": 0-1}}. Opcional.
    router_quality_file: Path | None = Field(default=None, alias="NEXARO_ROUTER_QUALITY_FILE")

    @field_validator(
        "router_confidence_threshold", "router_max_params_b", "router_quality_file", mode="before"
    )
    @classmethod
    def _empty_router_value_is_unset(cls, value: object) -> object:
        """Compose pasa «» cuando la variable no está en el .env: equivale a no configurarla."""
        return None if isinstance(value, str) and not value.strip() else value

    # Fábrica de software (ADR-0036): valores iniciales de un encargo nuevo; cada encargo guarda
    # los suyos. IVA: tipo general vigente en España, 21 % (Ley 37/1992, art. 90.Uno; consultado
    # el 2026-11-29). VERIFY si cambia o si el servicio tiene otro tipo o exención.
    factory_vat_percent: float = Field(default=21.0, ge=0, le=100, alias="FACTORY_VAT_PERCENT")
    factory_hourly_rate: float = Field(default=0.0, ge=0, le=1_000_000, alias="FACTORY_HOURLY_RATE")
    factory_contingency_percent: int = Field(
        default=10, ge=0, le=100, alias="FACTORY_CONTINGENCY_PERCENT"
    )
    # Empleo (ADR-0038): lectura de ofertas desde su enlace. Una petición por acción del usuario,
    # con defensa SSRF (solo IP públicas, puertos 80/443) en products/career/fetch.py.
    career_url_fetch_enabled: bool = Field(default=True, alias="CAREER_URL_FETCH_ENABLED")
    career_fetch_timeout_seconds: float = Field(
        default=10.0, gt=0, le=60, alias="CAREER_FETCH_TIMEOUT_SECONDS"
    )
    career_fetch_max_bytes: int = Field(
        default=3_000_000, ge=100_000, le=20_000_000, alias="CAREER_FETCH_MAX_BYTES"
    )

    # AI Gateway. Nube desactivada por defecto; activarla exige región, presupuesto y precios.
    ai_provider_order: Annotated[tuple[str, ...], NoDecode] = Field(
        default=("ollama",), alias="AI_PROVIDER_ORDER"
    )
    ai_allow_cloud: bool = Field(default=False, alias="AI_ALLOW_CLOUD")
    ai_max_output_tokens: int = Field(default=2048, gt=0, alias="AI_MAX_OUTPUT_TOKENS")
    ai_max_input_chars: int = Field(default=32_000, gt=0, alias="AI_MAX_INPUT_CHARS")
    ai_timeout_seconds: float = Field(default=180.0, gt=0, alias="AI_TIMEOUT_SECONDS")
    ai_max_retries: int = Field(default=1, ge=0, le=3, alias="AI_MAX_RETRIES")
    ai_breaker_threshold: int = Field(
        default=3, ge=1, le=4_294_967_295, alias="AI_BREAKER_THRESHOLD"
    )
    ai_breaker_cooldown_seconds: float = Field(
        default=30.0, gt=0, alias="AI_BREAKER_COOLDOWN_SECONDS"
    )
    ai_cloud_monthly_budget_usd: float | None = Field(
        default=None, gt=0, alias="AI_CLOUD_MONTHLY_BUDGET_USD"
    )
    aws_region: str | None = Field(default=None, alias="AWS_REGION")
    bedrock_model_id: str | None = Field(default=None, alias="BEDROCK_MODEL_ID")
    bedrock_price_input_per_1k: float | None = Field(
        default=None, gt=0, alias="BEDROCK_PRICE_INPUT_PER_1K"
    )
    bedrock_price_output_per_1k: float | None = Field(
        default=None, gt=0, alias="BEDROCK_PRICE_OUTPUT_PER_1K"
    )
    sagemaker_endpoint: str | None = Field(default=None, alias="SAGEMAKER_ENDPOINT")
    # Techo conservador por invocación SageMaker (USD). Debe cubrir la duración y tamaño máximos
    # de la petición según el tipo de instancia configurado para el endpoint.
    sagemaker_max_request_cost_usd: float | None = Field(
        default=None, gt=0, alias="SAGEMAKER_MAX_REQUEST_COST_USD"
    )

    # Colibrì (ADR-0061, docs/providers/COLIBRI.md): proveedor local opcional. Desactivado; para
    # usarlo hacen falta COLIBRI_ENABLED=true Y «colibri» en AI_PROVIDER_ORDER. El timeout es el
    # de la política (AI_TIMEOUT_SECONDS). `coli serve` escucha por defecto en el puerto 8000.
    colibri_enabled: bool = Field(default=False, alias="COLIBRI_ENABLED")
    colibri_base_url: str = Field(default="http://127.0.0.1:8000", alias="COLIBRI_BASE_URL")
    # Id que sirve `coli serve --model-id`. Colibrì sirve un único modelo por proceso.
    colibri_model: str = Field(default="", max_length=200, alias="COLIBRI_MODEL")
    # Solo si el servidor se arrancó con COLI_API_KEY.
    colibri_api_key: SecretStr | None = Field(default=None, alias="COLIBRI_API_KEY")

    @field_validator("colibri_api_key", mode="before")
    @classmethod
    def _empty_colibri_key_is_unset(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    allowed_origins: Annotated[frozenset[str], NoDecode] = Field(
        default=DEFAULT_ORIGINS, alias="ALLOWED_ORIGINS"
    )

    cookie_name: str = "nexaro_session"
    cookie_secure: bool = Field(default=False, alias="COOKIE_SECURE")
    session_max_age_seconds: int = Field(default=7 * 24 * 60 * 60, gt=0)

    login_max_attempts: int = Field(default=5, gt=0)
    login_window_seconds: int = Field(default=900, gt=0)
    login_max_tracked_keys: int = Field(default=10_000, gt=0)

    # Por defecto igual que login_max_attempts. Tras la NAT de Docker Desktop todos los clientes
    # llegan con la misma IP (la pasarela): ahí compose lo sube para que nadie bloquee a todos.
    login_ip_max_attempts: int | None = Field(default=None, gt=0, alias="LOGIN_IP_MAX_ATTEMPTS")

    api_key_requests_per_minute: int = Field(default=60, gt=0)

    # Abuso de recursos del modelo (CPU): ritmo por usuario y generaciones simultáneas.
    chat_requests_per_minute: int = Field(default=30, gt=0, alias="CHAT_REQUESTS_PER_MINUTE")
    chat_max_concurrent: int = Field(default=2, gt=0, alias="CHAT_MAX_CONCURRENT")
    chat_max_concurrent_per_user: int = Field(default=2, gt=0, alias="CHAT_MAX_CONCURRENT_PER_USER")
    health_cache_seconds: float = Field(default=0.0, ge=0, alias="HEALTH_CACHE_SECONDS")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO", alias="LOG_LEVEL"
    )
    log_format: Literal["json", "text"] = Field(default="json", alias="LOG_FORMAT")
    max_body_bytes: int = Field(default=2 * 1024 * 1024, gt=0, alias="MAX_BODY_BYTES")
    # Almacenamiento común de archivos (ADR-0030): tamaño por archivo (solo en la subida de
    # /api/files se permite superar MAX_BODY_BYTES) y cuota total por usuario.
    file_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0, alias="FILE_MAX_BYTES")
    file_quota_bytes: int = Field(default=500 * 1024 * 1024, gt=0, alias="FILE_QUOTA_BYTES")
    # Workspaces de proyecto para el runtime de agentes (APEX M1): un directorio privado por
    # usuario y proyecto. Vacío = junto a la base de datos (<DATABASE_PATH>/../agent-workspaces).
    agent_workspace_root: Path | None = Field(default=None, alias="AGENT_WORKSPACE_ROOT")
    agent_workspace_max_file_bytes: int = Field(
        default=1024 * 1024, gt=0, le=16 * 1024 * 1024, alias="AGENT_WORKSPACE_MAX_FILE_BYTES"
    )
    agent_workspace_quota_bytes: int = Field(
        default=50 * 1024 * 1024, gt=0, alias="AGENT_WORKSPACE_QUOTA_BYTES"
    )
    agent_workspace_max_entries: int = Field(
        default=2000, gt=0, le=100_000, alias="AGENT_WORKSPACE_MAX_ENTRIES"
    )
    # Ejecución en el servicio `executor` (APEX M3, docs/security/AGENT_EXECUTOR.md). Desactivada
    # por defecto; aun activada, cada ejecución consume una aprobación de M2.
    agent_execution_enabled: bool = Field(default=False, alias="AGENT_EXECUTION_ENABLED")
    agent_executor_socket: str = Field(
        default="/run/nexaro-executor/executor.sock", alias="AGENT_EXECUTOR_SOCKET"
    )
    agent_execution_timeout_seconds: int = Field(
        default=60, ge=1, le=120, alias="AGENT_EXECUTION_TIMEOUT_SECONDS"
    )
    agent_execution_max_output_bytes: int = Field(
        default=64 * 1024, ge=1024, le=256 * 1024, alias="AGENT_EXECUTION_MAX_OUTPUT_BYTES"
    )
    # Motor de ejecuciones de agentes (Enterprise M4, ADR-EAP-002). Desactivado: no arranca el
    # bucle; las ejecuciones se pueden crear y consultar, pero ningún paso se ejecuta.
    agent_runs_enabled: bool = Field(default=False, alias="AGENT_RUNS_ENABLED")
    agent_runs_lease_seconds: int = Field(
        default=300, ge=30, le=3600, alias="AGENT_RUNS_LEASE_SECONDS"
    )
    # Servidores MCP en contenedores propios (ADR-EAP-005):
    # `nombre=/run/mcp/nombre/server.sock,...`.
    # Solo sockets Unix bajo /run/mcp; se validan al arrancar. Vacío: sin MCP.
    mcp_servers: str = Field(default="", alias="MCP_SERVERS", max_length=2000)
    agent_runs_poll_seconds: float = Field(
        default=2.0, ge=0.1, le=60, alias="AGENT_RUNS_POLL_SECONDS"
    )
    # NEXARO Control Center (ADR-0052). Muestreo de métricas, servicios y alertas; 0 lo desactiva.
    control_sample_seconds: int = Field(default=60, ge=0, le=3600, alias="CONTROL_SAMPLE_SECONDS")
    control_retention_days: int = Field(default=7, ge=1, le=90, alias="CONTROL_RETENTION_DAYS")
    control_log_buffer: int = Field(default=2000, ge=100, le=20000, alias="CONTROL_LOG_BUFFER")
    control_requests_per_minute: int = Field(
        default=120, ge=10, le=2000, alias="CONTROL_REQUESTS_PER_MINUTE"
    )
    # Socket del servicio `controller` (perfil `control`). Vacío: sin control del ciclo de vida.
    controller_socket: str = Field(default="", alias="CONTROLLER_SOCKET")
    controller_action_timeout: int = Field(
        default=180, ge=10, le=900, alias="CONTROLLER_ACTION_TIMEOUT"
    )
    # NEXARO Private Network (ADR-0053): instantánea de Tailscale que escribe el agente de Windows
    # (scripts/remote_access.ps1 snapshot). Vacío: módulo desactivado.
    network_status_path: str = Field(default="", alias="NETWORK_STATUS_PATH")
    network_stale_seconds: int = Field(default=180, ge=30, le=86400, alias="NETWORK_STALE_SECONDS")
    # Nombres de equipo (HostName de Tailscale) que reconoces; los demás se marcan. Vacío: ninguno.
    network_known_devices: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(), alias="NETWORK_KNOWN_DEVICES"
    )

    @field_validator("network_known_devices", mode="before")
    @classmethod
    def _split_devices(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(item.strip().lower() for item in value.split(",") if item.strip())
        return value

    @field_validator("agent_workspace_root", mode="before")
    @classmethod
    def _empty_workspace_root_is_default(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def workspace_root(self) -> Path:
        return self.agent_workspace_root or self.database_path.parent / "agent-workspaces"

    # None = solo en desarrollo. Swagger/OpenAPI describen toda la superficie de la API.
    api_docs: bool | None = Field(default=None, alias="API_DOCS")

    # Obsidian (solo lectura). El Vault es UN directorio del host, sin propietario por usuario ni
    # por organización: por eso solo lo leen los administradores de la plataforma y, además, las
    # cuentas listadas en OBSIDIAN_ALLOWED_EMAILS. Los topes evitan que un Vault grande (o un
    # archivo enorme) bloquee el backend.
    obsidian_vault_path: str | None = Field(default=None, alias="OBSIDIAN_VAULT_PATH")
    obsidian_allowed_emails: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset(), alias="OBSIDIAN_ALLOWED_EMAILS"
    )
    obsidian_max_note_bytes: int = Field(default=1024 * 1024, gt=0, alias="OBSIDIAN_MAX_NOTE_BYTES")
    obsidian_max_files: int = Field(default=5000, gt=0, alias="OBSIDIAN_MAX_FILES")
    obsidian_requests_per_minute: int = Field(
        default=60, gt=0, alias="OBSIDIAN_REQUESTS_PER_MINUTE"
    )

    # Estado de las copias de seguridad que escribe scripts/backup_nexaro.ps1 (en el volumen de
    # datos). Solo lo lee el panel de operaciones.
    backup_status_path: Path | None = Field(default=None, alias="BACKUP_STATUS_PATH")

    # --- NEXARO IAM (ADR-0056) -------------------------------------------------------------
    # Inactividad máxima de una sesión (la duración absoluta sigue siendo session_max_age_seconds).
    iam_session_idle_timeout: int = Field(
        default=8 * 60 * 60, ge=300, le=7 * 24 * 60 * 60, alias="IAM_SESSION_IDLE_TIMEOUT"
    )
    # Ventana tras reautenticarse en la que se permiten operaciones sensibles.
    iam_reauth_window_seconds: int = Field(
        default=10 * 60, ge=60, le=60 * 60, alias="IAM_REAUTH_WINDOW_SECONDS"
    )
    # MFA obligatorio para administradores de la plataforma. Solo se desactiva en pruebas.
    iam_mfa_required_for_admins: bool = Field(default=True, alias="IAM_MFA_REQUIRED_FOR_ADMINS")
    # Clave AES-256 (32 bytes en base64) para cifrar los secretos TOTP. Sin ella, fuera de
    # producción, se crea y usa un archivo de clave junto a la base (ver docs/iam/CONFIGURATION.md).
    iam_totp_encryption_key: SecretStr | None = Field(default=None, alias="IAM_TOTP_ENCRYPTION_KEY")
    # WebAuthn: el RP ID es el nombre de host (sin puerto). Una IP no es un RP ID válido.
    iam_webauthn_rp_id: str = Field(default="localhost", alias="IAM_WEBAUTHN_RP_ID")
    iam_webauthn_rp_name: str = Field(default="NEXARO", alias="IAM_WEBAUTHN_RP_NAME")
    iam_webauthn_origin: Annotated[frozenset[str], NoDecode] = Field(
        default=frozenset({"http://localhost:8001"}), alias="IAM_WEBAUTHN_ORIGIN"
    )
    # Recuperación de contraseña: caducidad del enlace (máximo 15 minutos).
    iam_recovery_token_ttl: int = Field(default=900, ge=60, le=900, alias="IAM_RECOVERY_TOKEN_TTL")
    # Comprobación opcional contra Have I Been Pwned (k-anonimato, necesita salida a Internet).
    iam_password_breach_check: bool = Field(default=False, alias="IAM_PASSWORD_BREACH_CHECK")
    # Envío de correo: disabled (por defecto), file (desarrollo: .eml en disco) o smtp.
    iam_mail_backend: Literal["disabled", "file", "smtp"] = Field(
        default="disabled", alias="IAM_MAIL_BACKEND"
    )
    iam_mail_outbox_path: Path | None = Field(default=None, alias="IAM_MAIL_OUTBOX_PATH")
    iam_public_base_url: str | None = Field(default=None, alias="IAM_PUBLIC_BASE_URL")
    smtp_host: str | None = Field(default=None, alias="SMTP_HOST")
    smtp_port: int = Field(default=587, gt=0, le=65535, alias="SMTP_PORT")
    smtp_username: str | None = Field(default=None, alias="SMTP_USERNAME")
    smtp_password: SecretStr | None = Field(default=None, alias="SMTP_PASSWORD")
    smtp_from: str | None = Field(default=None, alias="SMTP_FROM")
    smtp_starttls: bool = Field(default=True, alias="SMTP_STARTTLS")

    @property
    def totp_key_path(self) -> Path:
        return self.database_path.parent / "iam-totp.key"

    @property
    def mail_outbox(self) -> Path:
        return self.iam_mail_outbox_path or self.database_path.parent / "mail-outbox"

    @field_validator(
        "iam_totp_encryption_key",
        "iam_public_base_url",
        "iam_mail_outbox_path",
        "smtp_host",
        "smtp_username",
        "smtp_password",
        "smtp_from",
        mode="before",
    )
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("iam_webauthn_origin", mode="before")
    @classmethod
    def _split_webauthn_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(item.strip() for item in value.split(",") if item.strip())
        return value

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(item.strip() for item in value.split(",") if item.strip())
        return value

    @field_validator("obsidian_allowed_emails", mode="before")
    @classmethod
    def _split_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(item.strip().lower() for item in value.split(",") if item.strip())
        return value

    @field_validator("ai_provider_order", mode="before")
    @classmethod
    def _split_providers(cls, value: object) -> object:
        if isinstance(value, str):
            return tuple(item.strip() for item in value.split(",") if item.strip())
        return value

    @model_validator(mode="after")
    def _gateway_is_consistent(self) -> "Settings":
        order = self.ai_provider_order
        if not order:
            raise ValueError("AI_PROVIDER_ORDER no puede estar vacío")
        unknown = set(order) - KNOWN_PROVIDERS
        if unknown:
            raise ValueError(f"Proveedores desconocidos en AI_PROVIDER_ORDER: {sorted(unknown)}")
        if "colibri" in order:
            if not self.colibri_enabled:
                raise ValueError("«colibri» está en AI_PROVIDER_ORDER: exige COLIBRI_ENABLED=true")
            if not self.colibri_model.strip():
                raise ValueError("Colibrì exige COLIBRI_MODEL (el --model-id de coli serve)")
            reason = local_base_url_error(self.colibri_base_url)
            if reason is not None:
                raise ValueError(f"COLIBRI_BASE_URL no es válida: {reason}")
        cloud = set(order) & CLOUD_PROVIDERS
        if not cloud:
            return self
        if not self.ai_allow_cloud:
            raise ValueError(
                "Hay proveedores en la nube en AI_PROVIDER_ORDER: exige AI_ALLOW_CLOUD=true"
            )
        if self.ai_cloud_monthly_budget_usd is None or not self.aws_region:
            raise ValueError("La nube exige AI_CLOUD_MONTHLY_BUDGET_USD y AWS_REGION")
        if "bedrock" in cloud and not (
            self.bedrock_model_id
            and self.bedrock_price_input_per_1k is not None
            and self.bedrock_price_output_per_1k is not None
        ):
            raise ValueError("Bedrock exige BEDROCK_MODEL_ID y los precios por 1.000 tokens")
        if "sagemaker" in cloud and not (
            self.sagemaker_endpoint and self.sagemaker_max_request_cost_usd is not None
        ):
            raise ValueError(
                "SageMaker exige SAGEMAKER_ENDPOINT y SAGEMAKER_MAX_REQUEST_COST_USD "
                "como máximo conservador por invocación"
            )
        return self

    @model_validator(mode="after")
    def _production_must_be_secure(self) -> "Settings":
        if self.environment == "production":
            if not self.cookie_secure:
                raise ValueError("En producción COOKIE_SECURE debe ser true")
            if any(origin.startswith("http://") for origin in self.allowed_origins):
                raise ValueError("En producción ALLOWED_ORIGINS debe usar solo https://")
            if self.iam_totp_encryption_key is None:
                raise ValueError("En producción IAM_TOTP_ENCRYPTION_KEY es obligatoria")
            if any(origin.startswith("http://") for origin in self.iam_webauthn_origin):
                raise ValueError("En producción IAM_WEBAUTHN_ORIGIN debe usar solo https://")
        if self.iam_mail_backend == "smtp" and not (self.smtp_host and self.smtp_from):
            raise ValueError("IAM_MAIL_BACKEND=smtp exige SMTP_HOST y SMTP_FROM")
        if self.iam_mail_backend != "disabled" and not self.iam_public_base_url:
            raise ValueError("El envío de correo exige IAM_PUBLIC_BASE_URL para construir enlaces")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
