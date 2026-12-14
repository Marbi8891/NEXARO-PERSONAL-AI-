from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator

from ai_gateway.router import Task as RouterTask
from nexaro_core.api_keys import DEFAULT_SCOPES
from products.personal_ai.prompts import AgentId, Mode

ModelName = Annotated[
    str, Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")
]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    conversation_id: str | None = Field(default=None, max_length=64)
    # Solo al crear la conversación: la mete en ese proyecto propio (ADR-0027). Con una
    # conversación existente se usa el proyecto que ya tenga.
    project_id: str | None = Field(default=None, max_length=64)
    # Opt-in: organización cuyos documentos se consultan para responder a este mensaje.
    document_organization_id: str | None = Field(default=None, max_length=64)
    # Agente especializado (ADR-0022). Sin él, `mode` (ADR-0020) elige general o tutor.
    # Agente predefinido (ADR-0022) o id de un agente personal activo del usuario.
    agent: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9-]+$")
    mode: Mode = "general"
    # Modelo de la conversación: nombre de un modelo instalado, «auto» (configurado con
    # respaldo) o nada (se mantiene el que tenga la conversación).
    model: str | None = Field(
        default=None, min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$"
    )
    # Temperatura de este mensaje (ADR-0032). Sin ella, la del modelo: no cambia el
    # comportamiento de los clientes que no la envían.
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    # NEXARO Router (ADR-0049), solo con model="router": modelo preferido por temática (debe
    # estar instalado; si no, decide el router) y si puede usar otro modelo cuando el elegido
    # falla. No amplían permisos: solo eligen entre los modelos que ya podría elegir a mano.
    router_preferences: dict[RouterTask, ModelName] | None = Field(default=None, max_length=8)
    router_fallback: bool = True

    # Adjuntos (ADR-0030): ids de archivos PROPIOS del almacenamiento común. Se comprueban con
    # el usuario autenticado; uno ajeno o inexistente da 404 y no se procesa nada.
    file_ids: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=5
    )

    @property
    def agent_id(self) -> str:
        """`agent` manda; `mode` se mantiene por compatibilidad (Python Learning Dashboard)."""
        return self.agent or self.mode


class ServiceChatRequest(ChatRequest):
    """Cuerpo de `POST /api/v1/chat` (clave de API). `store=False` (ADR-0054): NEXARO responde
    sin guardar la conversación; el cliente aporta el contexto en cada mensaje (minimización de
    datos para servicios como Python Learning Dashboard)."""

    store: bool = True

    @model_validator(mode="after")
    def _ephemeral_has_no_conversation(self) -> "ServiceChatRequest":
        if not self.store and self.conversation_id is not None:
            raise ValueError("store=false no admite conversation_id")
        return self


class UserAgentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    category: str = Field(default="general", max_length=40)
    base_agent: AgentId = "general"
    instructions: str = Field(default="", max_length=4000)
    tools: list[str] | None = Field(default=None, max_length=10)  # None: las del agente base
    model: str | None = Field(default=None, max_length=200)
    status: str = Field(default="active", pattern=r"^(active|disabled)$")


class UserAgentUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=40)
    base_agent: AgentId | None = None
    instructions: str | None = Field(default=None, max_length=4000)
    tools: list[str] | None = Field(default=None, max_length=10)
    model: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, pattern=r"^(active|disabled)$")


class _AgentEnterpriseFields(BaseModel):
    """Campos del registro de agentes de organización (Enterprise M2). Los valida
    `products.agent_runtime.registry`; aquí solo se acotan tamaños."""

    role: str | None = Field(default=None, pattern=r"^(coordinator|worker|supervisor)$")
    capabilities: list[str] | None = Field(default=None, max_length=20)
    autonomy_level: int | None = Field(default=None, ge=1, le=4)
    execution_limits: dict[str, int | float] | None = Field(default=None, max_length=10)
    registry_tools: list[str] | None = Field(default=None, max_length=20)


class OrgAgentCreateRequest(UserAgentCreateRequest, _AgentEnterpriseFields):
    pass


class OrgAgentUpdateRequest(UserAgentUpdateRequest, _AgentEnterpriseFields):
    pass


class ConversationRenameRequest(BaseModel):
    # El servicio normaliza espacios y vuelve a comprobar el límite (MAX_TITLE_CHARS).
    title: str = Field(min_length=1, max_length=200)


class MessageFeedbackRequest(BaseModel):
    """Valoración de una respuesta (ADR-0057). El motivo solo con «down»; lo comprueba el
    servicio y la base de datos."""

    model_config = {"extra": "forbid"}

    rating: Literal["up", "down"]
    reason: (
        Literal["incorrect", "incomplete", "ignored_instructions", "unsafe", "too_slow", "other"]
        | None
    ) = None


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=1024)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=1024)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class ReauthRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=128)
    new_password: str = Field(min_length=12, max_length=1024)


class MfaResetRequest(BaseModel):
    reason: str = Field(min_length=10, max_length=500)


class AdminSessionsRevokeRequest(BaseModel):
    reason: str = Field(default="", max_length=500)


class MfaPolicyRequest(BaseModel):
    required_all: bool


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=64)


class MfaDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)
    code: str = Field(min_length=1, max_length=64)


class PasskeyRegisterRequest(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=64)
    credential: dict[str, Any]
    name: str = Field(default="Passkey", max_length=80)


class PasskeyAuthenticateRequest(BaseModel):
    challenge_id: str = Field(min_length=1, max_length=64)
    credential: dict[str, Any]


class AdminCreateUserRequest(RegisterRequest):
    pass


class RegistrationSettingRequest(BaseModel):
    enabled: bool


class IntegrationSettingRequest(BaseModel):
    enabled: bool


class UserActiveRequest(BaseModel):
    active: bool


class OrganizationCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=2, max_length=63)


class MemberAddRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: str = Field(min_length=1, max_length=20)


class MemberRoleRequest(BaseModel):
    role: str = Field(min_length=1, max_length=20)


class ApiKeyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)
    scopes: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SCOPES), min_length=1, max_length=5
    )
    # 'pld': clave de Python Learning Dashboard; su uso aparece en Administración (ADR-0055)
    integration: Literal["pld"] | None = None


class DocumentCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=400_000)  # el servicio aplica el límite real
    source: str | None = Field(default=None, max_length=255)
    mime_type: str | None = Field(default=None, max_length=100)
    # ADR-0059: proyecto propio cuya organización de documentos es esta (si no, 404).
    project_id: str | None = Field(default=None, max_length=64)


class DocumentAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ExpenseCreateRequest(BaseModel):
    spent_on: date
    description: str = Field(min_length=1, max_length=200)
    amount_cents: int = Field(gt=0, le=100_000_000)
    category: str = Field(min_length=1, max_length=40)
    vat_cents: int = Field(default=0, ge=0, le=100_000_000)
    vendor: str | None = Field(default=None, max_length=120)


class ExpenseUpdateRequest(BaseModel):
    spent_on: date | None = None
    description: str | None = Field(default=None, min_length=1, max_length=200)
    amount_cents: int | None = Field(default=None, gt=0, le=100_000_000)
    category: str | None = Field(default=None, min_length=1, max_length=40)
    vat_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    vendor: str | None = Field(default=None, max_length=120)


class PromptVariable(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    label: str | None = Field(default=None, max_length=80)
    type: str = Field(default="text", max_length=20)
    required: bool = False
    default: str | None = Field(default=None, max_length=20_000)


class PromptCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    category: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=12)
    system_prompt: str = Field(default="", max_length=20_000)
    user_template: str = Field(min_length=1, max_length=20_000)
    variables: list[PromptVariable] = Field(default_factory=list, max_length=20)


class PromptUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    category: str | None = Field(default=None, min_length=1, max_length=80)
    tags: list[str] | None = Field(default=None, max_length=12)
    system_prompt: str | None = Field(default=None, max_length=20_000)
    user_template: str | None = Field(default=None, min_length=1, max_length=20_000)
    variables: list[PromptVariable] | None = Field(default=None, max_length=20)
    changelog: str = Field(default="Cambios", max_length=200)


class PromptRenderRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict, max_length=20)


class PromptInstallRequest(BaseModel):
    catalogue_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")


class ProjectCreateRequest(BaseModel):
    """Proyecto personal (ADR-0027). Normalización y límites en products/personal_ai/projects."""

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=8000)
    document_organization_id: str | None = Field(default=None, max_length=64)
    agent: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=200)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)
    instructions: str | None = Field(default=None, max_length=8000)
    document_organization_id: str | None = Field(default=None, max_length=64)
    agent: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=200)


class ConversationProjectRequest(BaseModel):
    project_id: str | None = Field(default=None, max_length=64)


MODEL_FIELD = Field(
    default=None, min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$"
)


class WritingCreateRequest(BaseModel):
    """Documento de Writing (ADR-0028). Normalización y límites en products/writing/documents."""

    title: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="document", max_length=20)
    content: str = Field(default="", max_length=200_000)
    project_id: str | None = Field(default=None, max_length=64)


class WritingUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    kind: str | None = Field(default=None, max_length=20)
    content: str | None = Field(default=None, max_length=200_000)
    project_id: str | None = Field(default=None, max_length=64)


class WritingAssistRequest(BaseModel):
    """`text`: la selección o el documento entero. El resultado es una propuesta: no se guarda."""

    action: str = Field(max_length=20)
    text: str = Field(min_length=1, max_length=24_000)
    tone: str | None = Field(default=None, max_length=20)
    instruction: str | None = Field(default=None, max_length=500)
    model: str | None = MODEL_FIELD


class DataColumn(BaseModel):
    name: str = Field(max_length=200)
    type: Literal["number", "text", "date", "boolean", "empty"]
    missing: int = Field(ge=0)
    unique: int = Field(ge=0)
    min: float | str | None = None
    max: float | str | None = None
    mean: float | None = None
    median: float | None = None
    top: list[tuple[str, int]] = Field(default_factory=list, max_length=10)


class DataSummary(BaseModel):
    """Resumen que la interfaz enseña al usuario antes de enviarlo (ADR-0028)."""

    name: str = Field(max_length=200)
    rows: int = Field(ge=0)
    columns: list[DataColumn] = Field(min_length=1, max_length=200)
    sample: list[list[str | float | int | bool | None]] = Field(default_factory=list, max_length=50)


class DataAnalyzeRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    summary: DataSummary
    project_id: str | None = Field(default=None, max_length=64)
    model: str | None = MODEL_FIELD


class FileUpdateRequest(BaseModel):
    """Renombrar o mover a un proyecto (ADR-0030). `project_id: null` lo saca del proyecto."""

    name: str | None = Field(default=None, min_length=1, max_length=255)
    project_id: str | None = Field(default=None, max_length=64)


class WorkspaceWriteRequest(BaseModel):
    """Escribir un archivo de texto en el workspace del proyecto (APEX M1). La ruta es relativa
    al workspace; el servidor la valida componente a componente."""

    path: str = Field(min_length=1, max_length=512)
    content: str = Field(max_length=16 * 1024 * 1024)


class ApprovalRequest(BaseModel):
    """Pedir la aprobación de una operación de agente (APEX M2). Pedirla no autoriza nada: la
    decide una persona y la consume el servidor una sola vez, con estos parámetros exactos."""

    tool: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")
    operation: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,63}$")
    params: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=600, ge=30, le=24 * 3600)


class ExecutionRequest(BaseModel):
    """Ejecutar una operación tipada en el workspace (APEX M3). Exige una aprobación ya decidida
    para EXACTAMENTE esta operación (`tool` = "python", `operation` y `params` idénticos)."""

    approval_id: str = Field(min_length=1, max_length=64)
    operation: Literal["python.run", "python.unittest"]
    params: dict[str, Any] = Field(default_factory=dict)


MODEL_NAME = r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$"


class ModelPullRequest(BaseModel):
    """Nombre de un modelo de la biblioteca de Ollama, con etiqueta opcional («phi4-mini»,
    «qwen2.5:3b»). Mismo formato que el selector de modelo del chat."""

    model: str = Field(min_length=1, max_length=200, pattern=MODEL_NAME)


class WritingStyleProfileCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=300)
    instructions: str = Field(min_length=1, max_length=2000)


class WritingStyleProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=300)
    instructions: str | None = Field(default=None, min_length=1, max_length=2000)


class NaturalizeRequest(BaseModel):
    """NEXARO Natural Writing Engine (ADR-0034). El texto no se guarda."""

    text: str = Field(min_length=1, max_length=6_000)
    kind: Literal["document", "email", "report", "article", "cv", "cover_letter", "proposal"] = (
        "document"
    )
    mode: Literal[
        "natural_rewrite", "editorial", "professional", "academic", "technical",
        "personal_voice", "minimal",
    ] = "natural_rewrite"  # fmt: skip
    tone: Literal["auto", "formal", "friendly", "neutral", "persuasive", "concise"] = "auto"
    edit_level: Literal["light", "balanced", "deep"] = "balanced"
    language: Literal["auto", "es", "en"] = "auto"
    analysis: bool = True
    # Voz personal: archivos PROPIOS del almacenamiento común como muestras de estilo.
    sample_file_ids: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=3
    )
    project_id: str | None = Field(default=None, max_length=64)
    style_profile_id: str | None = Field(default=None, max_length=64)
    model: str | None = MODEL_FIELD
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


FactoryStatus = Literal[
    "brief", "requisitos", "presupuesto", "propuesta", "en_curso", "entregado", "cancelado"
]


class EngagementCreateRequest(BaseModel):
    """Fábrica (ADR-0036). Importes en céntimos e IVA en puntos básicos: enteros exactos."""

    client_name: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=160)
    brief: str = Field(default="", max_length=20_000)
    project_id: str | None = Field(default=None, max_length=64)
    organization_id: str | None = Field(default=None, max_length=64)
    create_project: bool = False
    hourly_rate_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    contingency_pct: int | None = Field(default=None, ge=0, le=100)
    vat_bp: int | None = Field(default=None, ge=0, le=10_000)


class EngagementUpdateRequest(BaseModel):
    client_name: str | None = Field(default=None, min_length=1, max_length=120)
    title: str | None = Field(default=None, min_length=1, max_length=160)
    brief: str | None = Field(default=None, max_length=20_000)
    status: FactoryStatus | None = None
    project_id: str | None = Field(default=None, max_length=64)
    organization_id: str | None = Field(default=None, max_length=64)
    hourly_rate_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    contingency_pct: int | None = Field(default=None, ge=0, le=100)
    vat_bp: int | None = Field(default=None, ge=0, le=10_000)


class RequirementItem(BaseModel):
    kind: Literal["funcional", "no_funcional", "supuesto", "pregunta"]
    text: str = Field(min_length=1, max_length=1000)
    origin: Literal["ia", "usuario"] = "usuario"


class RequirementsRequest(BaseModel):
    items: list[RequirementItem] = Field(default_factory=list, max_length=100)


class WorkItem(BaseModel):
    phase: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    hours: float = Field(gt=0, le=1000)
    origin: Literal["ia", "usuario"] = "usuario"


class WorkItemsRequest(BaseModel):
    items: list[WorkItem] = Field(default_factory=list, max_length=200)


class QuoteWorkItem(WorkItem):
    """Tarea de un borrador de presupuesto: `covers` son posiciones (desde 0) de requisitos."""

    covers: list[int] = Field(default_factory=list, max_length=100)


class QuoteDraftRequest(BaseModel):
    requirements: list[RequirementItem] = Field(default_factory=list, max_length=100)
    work_items: list[QuoteWorkItem] = Field(min_length=1, max_length=200)


class FactorySuggestRequest(BaseModel):
    model: str | None = MODEL_FIELD
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)


# ---------------------------------------------------------------- Career Assistant (ADR-0037)
# Formas y límites gruesos aquí; normalización, reglas por tipo y propietario en products/career.

CareerStatus = Literal[
    "detectada",
    "pendiente_analisis",
    "analizada",
    "cv_preparado",
    "candidatura_preparada",
    "aplicada",
    "entrevista",
    "segunda_entrevista",
    "oferta_recibida",
    "rechazada",
    "descartada",
    "cerrada",
]
CareerCategory = Literal[
    "formacion", "experiencia", "tecnica", "herramienta", "idioma", "personal", "condicion", "otro"
]
Modality = Literal["remote", "hybrid", "onsite"]


class CareerProfileRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    headline: str | None = Field(default=None, max_length=160)
    summary: str | None = Field(default=None, max_length=3000)
    location: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=254)
    links: list[str] | None = Field(default=None, max_length=30)
    desired_roles: list[str] | None = Field(default=None, max_length=30)
    sectors: list[str] | None = Field(default=None, max_length=30)
    contract_types: list[str] | None = Field(default=None, max_length=30)
    accepts_remote: bool | None = None
    accepts_hybrid: bool | None = None
    accepts_onsite: bool | None = None
    has_driving_licence: bool | None = None
    has_vehicle: bool | None = None
    max_distance_km: int | None = Field(default=None, ge=0, le=20_000)
    min_salary_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    workday: str | None = Field(default=None, max_length=80)
    availability: str | None = Field(default=None, max_length=120)


class CareerItemRequest(BaseModel):
    kind: Literal["experience", "education", "certification", "skill", "language", "project"]
    title: str = Field(min_length=1, max_length=200)
    organization: str = Field(default="", max_length=200)
    start_month: str | None = Field(default=None, max_length=7)
    end_month: str | None = Field(default=None, max_length=7)
    status: str | None = Field(default=None, max_length=20)
    level: str | None = Field(default=None, max_length=20)
    category: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=4000)
    details: dict[str, str | list[str]] = Field(default_factory=dict, max_length=20)
    related_item_id: int | None = Field(default=None, ge=1)
    position: int = Field(default=0, ge=0, le=10_000)
    needs_verification: bool = False


class CareerImportRequest(BaseModel):
    """Perfil propio (`nexaro-career-profile`) o una exportación (`nexaro-career-export`). Solo
    se importan datos, preferencias y elementos; la validación fina está en products/career."""

    format: Literal["nexaro-career-profile", "nexaro-career-export"]
    profile: dict[str, Any] | None = None
    items: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


class CareerItemUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    organization: str | None = Field(default=None, max_length=200)
    start_month: str | None = Field(default=None, max_length=7)
    end_month: str | None = Field(default=None, max_length=7)
    status: str | None = Field(default=None, max_length=20)
    level: str | None = Field(default=None, max_length=20)
    category: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=4000)
    details: dict[str, str | list[str]] | None = Field(default=None, max_length=20)
    related_item_id: int | None = Field(default=None, ge=1)
    position: int | None = Field(default=None, ge=0, le=10_000)
    needs_verification: bool | None = None


class CareerOfferFields(BaseModel):
    company: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    sector: str | None = Field(default=None, max_length=120)
    modality: Modality | None = None
    contract_type: str | None = Field(default=None, max_length=80)
    workday: str | None = Field(default=None, max_length=80)
    salary_min_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    salary_max_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    requires_vehicle: bool | None = None


class CareerApplicationCreateRequest(CareerOfferFields):
    raw_text: str = Field(min_length=1, max_length=60_000)
    source: Literal["paste", "manual"] = "paste"
    url: str | None = Field(default=None, max_length=2000)


class CareerFromUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2000)


class CareerApplicationUpdateRequest(BaseModel):
    status: CareerStatus | None = None
    applied_on: str | None = Field(default=None, max_length=10)
    follow_up_on: str | None = Field(default=None, max_length=10)
    expected_salary_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    next_step: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=10_000)
    offer: CareerOfferFields | None = None


class CareerRequirement(BaseModel):
    importance: Literal["obligatorio", "valorable"]
    category: CareerCategory
    text: str = Field(min_length=1, max_length=500)
    origin: Literal["ia", "usuario"] = "usuario"


class CareerRequirementsRequest(BaseModel):
    items: list[CareerRequirement] = Field(default_factory=list, max_length=60)
    extracted_model: str | None = Field(default=None, max_length=200)


class CareerAssistRequest(BaseModel):
    """Llamada al modelo. `allow_cloud`: confirma que el texto puede salir a un proveedor en la
    nube cuando la plataforma lo tiene habilitado (por defecto, solo local)."""

    model: str | None = MODEL_FIELD
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    allow_cloud: bool = False


class CareerMatchSuggestRequest(CareerAssistRequest):
    positions: list[int] = Field(min_length=1, max_length=8)


class CareerVerdict(BaseModel):
    position: int = Field(ge=1, le=200)
    verdict: Literal["cumple", "parcial", "no_cumple", "sin_datos"]
    evidence: list[int] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=300)


class CareerMatchRequest(BaseModel):
    verdicts: list[CareerVerdict] = Field(default_factory=list, max_length=60)
    model: str | None = Field(default=None, max_length=200)
    # `offer.requirements_revision` de los requisitos revisados (los veredictos son de esos).
    requirements_revision: str = Field(min_length=1, max_length=64)


class PromptPackCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    prompt_ids: list[str] = Field(min_length=1, max_length=100)
    version: str = Field(default="1.0.0", min_length=5, max_length=40)


class PromptPackImportRequest(BaseModel):
    manifest: dict[str, Any]


class PromptPackInstallRequest(BaseModel):
    # La política debe decidirse explícitamente antes de registrar la instalación idempotente.
    conflict_strategy: Literal["skip", "duplicate"]
