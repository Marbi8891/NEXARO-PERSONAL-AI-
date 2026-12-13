"""Contratos versionados de la plataforma de agentes (Enterprise M1, ADR-EAP-002).

Solo tipos, validación y reglas puras: sin base de datos, sin red, sin modelo. Los módulos que
vendrán (registro, motor de tareas, orquestador, políticas, herramientas, supervisor) dependen de
este archivo; este archivo no depende de ninguno de ellos.

Reglas que fija y que los tests protegen:

- **Estados de tarea** y transiciones permitidas. Un estado terminal no sale nunca.
- **Límites de ejecución**: una delegación nunca recibe más presupuesto que quien delega.
- **Herramientas**: una herramienta que escribe, ejecuta, comunica, administra u opera fuera no
  puede declararse «sin efectos» para esquivar aprobaciones.
- **Mensajes entre agentes**: inmutables, sin campos extra, con tamaño acotado. Un agente no se
  envía mensajes a sí mismo ni toca el estado de otro: solo publica mensajes.
- **Autonomía**: la tabla de abajo es el MÁXIMO que concede cada nivel. Las políticas de la
  organización solo pueden restringirla (M5). La salida de un modelo nunca es una autorización.
- **Reintentos**: nunca se repite una operación con efectos cuyo resultado sea incierto.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from enum import Enum, IntEnum
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Mismo formato que los nombres de herramienta y operación de `approvals` (APEX M2).
NAME_PATTERN = r"^[a-z][a-z0-9_.-]{0,63}$"
# Mismo formato que los permisos de organización sembrados en 0002 (`agents:run`, `tasks:write`).
PERMISSION_PATTERN = r"^[a-z_]+:[a-z_]+$"
# Agentes integrados («developer») o UUID de agentes de organización.
AGENT_REF_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$"
MESSAGE_CONTRACT: Final = "nexaro.agent_message.v1"
MAX_PAYLOAD_BYTES = 32 * 1024


class ContractError(ValueError):
    """Violación de un contrato (mensaje apto para registrar, sin contenido del usuario)."""


# --- estados de tarea ------------------------------------------------------------------------


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING = "waiting"  # a la espera de una aprobación humana o de otra tarea
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"  # necesita una persona: efecto incierto, política o límite alcanzado
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})

TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({TaskStatus.RUNNING, TaskStatus.BLOCKED, TaskStatus.CANCELLED}),
    TaskStatus.RUNNING: frozenset(
        {
            # Vuelta a PENDING solo al recuperar tras un reinicio SIN efecto en curso; con un
            # efecto en curso la recuperación lleva a BLOCKED (decide una persona).
            TaskStatus.PENDING,
            TaskStatus.WAITING,
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.BLOCKED,
            TaskStatus.CANCELLED,
        }
    ),
    TaskStatus.WAITING: frozenset(
        {TaskStatus.RUNNING, TaskStatus.BLOCKED, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.BLOCKED: frozenset({TaskStatus.PENDING, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}


def transition(current: TaskStatus, target: TaskStatus) -> TaskStatus:
    """Devuelve `target` si la transición está permitida; si no, `ContractError`."""
    if target not in TRANSITIONS[current]:
        raise ContractError(f"Transición no permitida: {current.value} -> {target.value}")
    return target


# --- niveles y clasificación -----------------------------------------------------------------


class AutonomyLevel(IntEnum):
    L1_ADVISORY = 1
    L2_ASSISTED = 2
    L3_CONTROLLED_AUTO = 3
    L4_ADVANCED = 4


class RiskLevel(IntEnum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class ToolCategory(str, Enum):
    READ = "read"
    WRITE = "write"
    EXECUTE = "execute"
    COMMUNICATION = "communication"
    RESEARCH = "research"
    ADMINISTRATION = "administration"
    EXTERNAL = "external"


# Categorías que siempre cambian algo fuera del propio razonamiento del agente.
MUTATING_CATEGORIES = frozenset(
    {
        ToolCategory.WRITE,
        ToolCategory.EXECUTE,
        ToolCategory.COMMUNICATION,
        ToolCategory.ADMINISTRATION,
        ToolCategory.EXTERNAL,
    }
)


class _Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- límites de ejecución --------------------------------------------------------------------


class ExecutionLimits(_Contract):
    """Presupuesto de una ejecución. `max_cost_usd = 0` significa solo modelos locales."""

    max_steps: int = Field(default=20, ge=1, le=500)
    max_tool_calls: int = Field(default=20, ge=0, le=1000)
    max_output_tokens: int = Field(default=20_000, ge=1, le=2_000_000)
    max_seconds: int = Field(default=600, ge=1, le=86_400)
    max_cost_usd: float = Field(default=0.0, ge=0.0, le=10_000.0)
    max_delegation_depth: int = Field(default=0, ge=0, le=3)

    def allows_delegation_of(self, child: ExecutionLimits) -> bool:
        """Una delegación consume un nivel de profundidad y nunca recibe más que su origen."""
        return (
            self.max_delegation_depth >= 1
            and child.max_delegation_depth <= self.max_delegation_depth - 1
            and child.max_steps <= self.max_steps
            and child.max_tool_calls <= self.max_tool_calls
            and child.max_output_tokens <= self.max_output_tokens
            and child.max_seconds <= self.max_seconds
            and child.max_cost_usd <= self.max_cost_usd
        )


# --- herramientas ----------------------------------------------------------------------------


def _object_schema(value: dict[str, Any]) -> dict[str, Any]:
    if value.get("type") != "object":
        raise ValueError("El esquema debe describir un objeto JSON (type: object)")
    return value


class ToolContract(_Contract):
    """Lo que el registro de herramientas (M6) guarda de cada herramienta."""

    name: str = Field(pattern=NAME_PATTERN)
    version: int = Field(ge=1)
    category: ToolCategory
    risk: RiskLevel
    side_effects: bool
    # Idempotente: repetirla con la misma clave produce el mismo efecto una sola vez.
    idempotent: bool
    required_permission: str = Field(pattern=PERMISSION_PATTERN)
    timeout_seconds: float = Field(gt=0, le=600)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]

    @field_validator("input_schema", "output_schema")
    @classmethod
    def _schemas(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _object_schema(value)

    @model_validator(mode="after")
    def _consistent(self) -> ToolContract:
        if self.category in MUTATING_CATEGORIES and not self.side_effects:
            raise ValueError(f"Una herramienta de categoría {self.category.value} tiene efectos")
        if self.category is ToolCategory.ADMINISTRATION and self.risk < RiskLevel.HIGH:
            raise ValueError("Una herramienta de administración es de riesgo alto o crítico")
        if self.category is ToolCategory.EXTERNAL and self.risk < RiskLevel.MEDIUM:
            raise ValueError("Una operación externa es como mínimo de riesgo medio")
        return self


# --- mensajes entre agentes ------------------------------------------------------------------


class AgentMessage(_Contract):
    """Mensaje inmutable entre agentes. El orquestador lo enruta; nadie lo modifica."""

    contract: Literal["nexaro.agent_message.v1"] = MESSAGE_CONTRACT
    message_id: uuid.UUID
    organization_id: str = Field(min_length=1, max_length=64)
    run_id: uuid.UUID
    step_id: uuid.UUID | None = None
    sender: str = Field(pattern=AGENT_REF_PATTERN)
    recipient: str = Field(pattern=AGENT_REF_PATTERN)
    kind: Literal["task", "result", "review", "escalation", "cancel"]
    payload: dict[str, Any]
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at debe llevar zona horaria")
        return value

    @field_validator("payload")
    @classmethod
    def _bounded(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            raise ValueError("payload no serializable a JSON") from None
        if len(text.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError(f"payload supera {MAX_PAYLOAD_BYTES} bytes")
        return value

    @model_validator(mode="after")
    def _distinct(self) -> AgentMessage:
        if self.sender == self.recipient:
            raise ValueError("Un agente no se envía mensajes a sí mismo")
        return self


# --- autonomía y reintentos ------------------------------------------------------------------

# Riesgo máximo que cada nivel ejecuta SIN aprobación humana, para herramientas con efectos.
# None: ninguna herramienta con efectos se ejecuta sin aprobación.
_AUTO_RISK_CEILING: dict[AutonomyLevel, RiskLevel | None] = {
    AutonomyLevel.L1_ADVISORY: None,
    AutonomyLevel.L2_ASSISTED: None,
    AutonomyLevel.L3_CONTROLLED_AUTO: RiskLevel.LOW,
    AutonomyLevel.L4_ADVANCED: RiskLevel.MEDIUM,
}


def may_execute(level: AutonomyLevel, tool: ToolContract) -> bool:
    """L1 solo propone: no ejecuta nada, ni siquiera lecturas."""
    return level >= AutonomyLevel.L2_ASSISTED


def approval_required(level: AutonomyLevel, tool: ToolContract) -> bool:
    """Cota superior de autonomía. La política de la organización solo puede añadir aprobaciones.

    Administración y riesgo crítico requieren siempre una persona, en cualquier nivel.
    """
    if not may_execute(level, tool):
        raise ContractError("El nivel L1 no ejecuta herramientas")
    if tool.category is ToolCategory.ADMINISTRATION or tool.risk >= RiskLevel.CRITICAL:
        return True
    if not tool.side_effects:
        return False
    ceiling = _AUTO_RISK_CEILING[level]
    return ceiling is None or tool.risk > ceiling


def may_retry(
    tool: ToolContract, *, attempt: int, max_attempts: int, definitely_not_applied: bool
) -> bool:
    """¿Se puede repetir automáticamente el intento `attempt` (1, 2...)?

    Sin efectos o idempotente: sí, hasta el límite. Con efectos y no idempotente: solo si se sabe
    con certeza que el intento anterior no llegó a aplicarse (p. ej. rechazado antes de ejecutar).
    Un tiempo agotado o una conexión cortada NO es esa certeza. Cada repetición de una operación
    aprobada necesita además una aprobación nueva: las aprobaciones son de un solo uso.
    """
    if attempt < 1 or max_attempts < 1:
        raise ContractError("attempt y max_attempts empiezan en 1")
    if attempt >= max_attempts:
        return False
    if not tool.side_effects or tool.idempotent:
        return True
    return definitely_not_applied
