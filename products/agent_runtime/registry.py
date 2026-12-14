"""Registro de agentes (Enterprise M2, ADR-EAP-002): versiones inmutables de agentes de
organización.

Una versión guarda lo que define el comportamiento (rol, agente base, instrucciones, herramientas,
modelo, capacidades, autonomía y límites). Nombre, descripción, categoría y estado son metadatos y
no crean versión. `agents.current_version` apunta a la vigente; las anteriores se conservan para
que una ejecución (M4) pueda decir con qué versión trabajó.

Reglas (las protegen los tests):

- Las capacidades son etiquetas declarativas para elegir delegado: no conceden nada.
- Un `supervisor` no recibe herramientas con efectos.
- Solo un `coordinator` puede delegar (`max_delegation_depth >= 1`); el resto, 0.
- L4 está desactivado hasta que el modelo supere una evaluación medible (AUTONOMY_MODEL §6).
- La política de la organización (M5) solo podrá restringir estos valores, nunca ampliarlos.

No importa de otros productos (tests/unit/test_architecture.py): la composición con los agentes
de organización de `personal_ai` está en `nexaro_api.agent_registry`.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from products.agent_runtime import tools as tools_module
from products.agent_runtime.contracts import (
    MUTATING_CATEGORIES,
    NAME_PATTERN,
    AutonomyLevel,
    ExecutionLimits,
    ToolCategory,
    ToolContract,
)


class RegistryValidationError(ValueError):
    """Mensaje apto para el usuario."""


class VersionNotFoundError(LookupError):
    """Agente o versión inexistente en esa organización."""


ROLES = ("coordinator", "worker", "supervisor")
DEFAULT_ROLE = "worker"
DEFAULT_AUTONOMY = AutonomyLevel.L2_ASSISTED
MAX_AUTONOMY = AutonomyLevel.L3_CONTROLLED_AUTO
MAX_CAPABILITIES = 20
_CAPABILITY = re.compile(NAME_PATTERN)

# Categoría de cada herramienta de chat que puede tener un agente, sacada de su contrato en el
# registro de herramientas (M6). Una herramienta sin contrato no aparece y se rechaza.
TOOL_CATEGORIES: dict[str, ToolCategory] = {
    chat: tools_module.REGISTRY.for_chat_tool(chat).category for chat in tools_module.CHAT_TOOLS
}

# Campos que, al cambiar, crean una versión nueva.
VERSIONED_FIELDS = (
    "role",
    "base_agent",
    "instructions",
    "tools",
    "model",
    "capabilities",
    "autonomy_level",
    "execution_limits",
    "registry_tools",
)
MAX_REGISTRY_TOOLS = 20


def _limits_json(limits: ExecutionLimits) -> str:
    return json.dumps(limits.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def validate_enterprise_fields(
    data: dict[str, Any],
    tools: list[str],
    resolve: Callable[[str], ToolContract] | None = None,
) -> dict[str, Any]:
    """Valida rol, capacidades, autonomía, límites y herramientas del registro concedidas
    (`registry_tools`, M6b). `tools` (de chat) ya viene validado contra el agente base;
    `resolve` da el contrato de una herramienta del registro (por defecto, solo las integradas).
    Devuelve los valores normalizados; los ausentes toman el valor por defecto."""
    role = data.get("role", DEFAULT_ROLE)
    if role not in ROLES:
        raise RegistryValidationError("Rol no válido")

    raw_caps = data.get("capabilities", [])
    if not isinstance(raw_caps, list) or not all(isinstance(c, str) for c in raw_caps):
        raise RegistryValidationError("Las capacidades deben ser una lista de etiquetas")
    capabilities = sorted(set(raw_caps))
    if len(capabilities) > MAX_CAPABILITIES:
        raise RegistryValidationError(f"Máximo {MAX_CAPABILITIES} capacidades")
    bad = [c for c in capabilities if not _CAPABILITY.match(c)]
    if bad:
        raise RegistryValidationError(
            "Capacidad no válida (minúsculas, cifras, '.', '_' o '-'): " + ", ".join(bad[:3])
        )

    try:
        autonomy = AutonomyLevel(int(data.get("autonomy_level", DEFAULT_AUTONOMY)))
    except (TypeError, ValueError):
        raise RegistryValidationError("Nivel de autonomía no válido (1-4)") from None
    if autonomy > MAX_AUTONOMY:
        raise RegistryValidationError("El nivel L4 está desactivado hasta superar la evaluación")

    raw_limits = data.get("execution_limits") or {}
    if isinstance(raw_limits, ExecutionLimits):
        limits = raw_limits
    else:
        try:
            limits = ExecutionLimits.model_validate(raw_limits)
        except ValidationError as error:
            field = ".".join(str(p) for p in error.errors()[0]["loc"]) or "execution_limits"
            raise RegistryValidationError(f"Límite de ejecución no válido: {field}") from None
    if role == "coordinator" and limits.max_delegation_depth < 1:
        raise RegistryValidationError("Un coordinador necesita max_delegation_depth >= 1")
    if role != "coordinator" and limits.max_delegation_depth != 0:
        raise RegistryValidationError("Solo un coordinador puede delegar")

    unknown = [t for t in tools if t not in TOOL_CATEGORIES]
    if unknown:
        raise RegistryValidationError("Herramienta sin categoría registrada: " + ", ".join(unknown))
    categories = [TOOL_CATEGORIES[t] for t in tools]

    raw_registry = data.get("registry_tools", [])
    if not isinstance(raw_registry, list) or not all(isinstance(t, str) for t in raw_registry):
        raise RegistryValidationError("registry_tools debe ser una lista de nombres")
    registry_tools = sorted(set(raw_registry))
    if len(registry_tools) > MAX_REGISTRY_TOOLS:
        raise RegistryValidationError(f"Máximo {MAX_REGISTRY_TOOLS} herramientas del registro")
    resolve = resolve or tools_module.REGISTRY.get
    for name in registry_tools:
        if name in tools_module.CHAT_TOOLS.values():
            raise RegistryValidationError(f"{name} se concede con 'tools', no con registry_tools")
        try:
            categories.append(resolve(name).category)
        except tools_module.ToolNotFoundError:
            raise RegistryValidationError(f"Herramienta sin contrato: {name}") from None
    if role == "supervisor" and any(c in MUTATING_CATEGORIES for c in categories):
        raise RegistryValidationError("Un supervisor no puede tener herramientas con efectos")

    return {
        "role": role,
        "capabilities": capabilities,
        "autonomy_level": int(autonomy),
        "execution_limits": limits.model_dump(mode="json"),
        "registry_tools": registry_tools,
    }


def behaviour(agent: dict[str, Any]) -> dict[str, Any]:
    """Los campos versionados de un agente, normalizados para comparar."""
    return {
        "role": agent["role"],
        "base_agent": agent["base_agent"],
        "instructions": agent["instructions"],
        "tools": sorted(agent["tools"]),
        "model": agent["model"],
        "capabilities": sorted(agent["capabilities"]),
        "autonomy_level": int(agent["autonomy_level"]),
        "execution_limits": dict(sorted(agent["execution_limits"].items())),
        "registry_tools": sorted(agent.get("registry_tools", [])),
    }


def insert_version(
    db: sqlite3.Connection,
    organization_id: str,
    agent_id: str,
    version: int,
    values: dict[str, Any],
    user_id: str | None,
) -> None:
    db.execute(
        "INSERT INTO agent_versions (organization_id, agent_id, version, role, base_agent,"
        " instructions, tools, model, capabilities, autonomy_level, execution_limits, created_by,"
        " registry_tools) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            organization_id,
            agent_id,
            version,
            values["role"],
            values["base_agent"],
            values["instructions"],
            json.dumps(sorted(values["tools"])),
            values["model"],
            json.dumps(sorted(values["capabilities"])),
            int(values["autonomy_level"]),
            _limits_json(ExecutionLimits.model_validate(values["execution_limits"])),
            user_id,
            json.dumps(sorted(values.get("registry_tools", []))),
        ),
    )


def _version_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["tools"] = json.loads(item["tools"])
    item["capabilities"] = json.loads(item["capabilities"])
    item["execution_limits"] = json.loads(item["execution_limits"])
    item["registry_tools"] = json.loads(item["registry_tools"])
    return item


def list_versions(
    db: sqlite3.Connection, organization_id: str, agent_id: str
) -> list[dict[str, Any]]:
    """Versiones de un agente, la más reciente primero. Agente de otra organización: no existe."""
    if (
        db.execute(
            "SELECT 1 FROM agents WHERE id = ? AND organization_id = ?",
            (agent_id, organization_id),
        ).fetchone()
        is None
    ):
        raise VersionNotFoundError
    rows = db.execute(
        "SELECT agent_id, version, role, base_agent, instructions, tools, model, capabilities,"
        " autonomy_level, execution_limits, created_by, created_at, registry_tools"
        " FROM agent_versions"
        " WHERE agent_id = ? AND organization_id = ? ORDER BY version DESC",
        (agent_id, organization_id),
    ).fetchall()
    return [_version_row(r) for r in rows]


def get_version(
    db: sqlite3.Connection, organization_id: str, agent_id: str, version: int
) -> dict[str, Any]:
    row = db.execute(
        "SELECT agent_id, version, role, base_agent, instructions, tools, model, capabilities,"
        " autonomy_level, execution_limits, created_by, created_at, registry_tools"
        " FROM agent_versions"
        " WHERE agent_id = ? AND organization_id = ? AND version = ?",
        (agent_id, organization_id, version),
    ).fetchone()
    if row is None:
        raise VersionNotFoundError
    return _version_row(row)


def has_runs(db: sqlite3.Connection, organization_id: str, agent_id: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM agent_runs WHERE agent_id = ? AND organization_id = ? LIMIT 1",
            (agent_id, organization_id),
        ).fetchone()
        is not None
    )
