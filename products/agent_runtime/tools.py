"""Registro de herramientas (Enterprise M6, AGENT_PLATFORM_DESIGN §4).

Toda herramienta que un agente pueda usar es un `ToolContract`: nombre, versión, categoría, riesgo,
efectos, idempotencia, permiso, tiempo máximo y esquemas de entrada y salida. No hay herramientas
sin contrato.

- **Validación:** la entrada se valida antes de llamar y la salida después. Una salida que no
  valida es un fallo del paso, no un dato. Los esquemas usan un subconjunto pequeño de JSON Schema
  (`type`, `properties`, `required`, `additionalProperties`, `items`, `enum`, longitudes y rangos);
  una palabra clave fuera de él se rechaza al registrar, para no aceptar una restricción que nadie
  comprueba.
- **Activación por organización (`organization_tools`):** las herramientas sin efectos están
  activas por defecto; las que tienen efectos están desactivadas hasta que alguien con
  `agents:manage` las active.
- **Pasos:** `step_spec` convierte una llamada en un paso del motor (M4). Los flags de efectos e
  idempotencia salen del contrato, nunca de quien pide la llamada.

No importa de otros productos (tests/unit/test_architecture.py). Los manejadores que necesitan
otros productos (p. ej. buscar documentos) se componen en `nexaro_api.agent_tools`.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from products.agent_runtime.contracts import RiskLevel, ToolCategory, ToolContract
from products.agent_runtime.engine import StepSpec
from products.agent_runtime.operations import OPERATIONS

STEP_PREFIX = "tool:"
_KEYWORDS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "maxItems",
    # Anotaciones: no restringen nada, se ignoran al validar.
    "description",
    "title",
    "default",
    "examples",
    "$schema",
}
_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,),
    "array": (list,),
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}


class ToolError(ValueError):
    """Llamada no válida (mensaje apto para el usuario)."""


class ToolNotFoundError(LookupError):
    pass


# --- validación de esquemas ------------------------------------------------------------------


def check_schema(schema: dict[str, Any], path: str = "$") -> None:
    """Rechaza esquemas con palabras clave o tipos que `validate` no comprueba."""
    unknown = set(schema) - _KEYWORDS
    if unknown:
        raise ToolError(f"Esquema con palabras clave no soportadas en {path}: {sorted(unknown)}")
    if schema.get("type") not in _TYPES:
        raise ToolError(f"Esquema sin tipo soportado en {path}")
    for name, sub in schema.get("properties", {}).items():
        check_schema(sub, f"{path}.{name}")
    if "items" in schema:
        check_schema(schema["items"], f"{path}[]")


def validate(schema: dict[str, Any], value: Any, path: str = "$") -> None:
    """Valida `value` contra `schema` (subconjunto de `check_schema`). Error con la ruta exacta."""
    kind = schema["type"]
    # En JSON un booleano no es un número: Python sí lo considera int.
    if not isinstance(value, _TYPES[kind]) or (kind != "boolean" and isinstance(value, bool)):
        raise ToolError(f"{path}: se esperaba {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ToolError(f"{path}: valor no permitido")
    if isinstance(value, str) and not (
        schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 1 << 30)
    ):
        raise ToolError(f"{path}: longitud fuera de rango")
    if isinstance(value, (int, float)) and not (
        schema.get("minimum", float("-inf")) <= value <= schema.get("maximum", float("inf"))
    ):
        raise ToolError(f"{path}: fuera de rango")
    if isinstance(value, list):
        if len(value) > schema.get("maxItems", 1 << 30):
            raise ToolError(f"{path}: demasiados elementos")
        for i, item in enumerate(value):
            validate(schema["items"], item, f"{path}[{i}]")
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        missing = [k for k in schema.get("required", []) if k not in value]
        if missing:
            raise ToolError(f"{path}: falta {missing[0]}")
        # Por defecto, cerrado: un campo inesperado es un error (no se ignora en silencio).
        if not schema.get("additionalProperties", False):
            extra = sorted(set(value) - set(properties))
            if extra:
                raise ToolError(f"{path}: campo no permitido {extra[0]}")
        for name, item in value.items():
            if name in properties:
                validate(properties[name], item, f"{path}.{name}")


# --- registro --------------------------------------------------------------------------------


def _obj(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


_HIT = _obj(
    {
        "document_id": {"type": "string", "maxLength": 64},
        "title": {"type": "string", "maxLength": 300},
        "ordinal": {"type": "integer", "minimum": 0},
        "snippet": {"type": "string", "maxLength": 2000},
    },
    ["document_id", "title", "ordinal", "snippet"],
)
_EXEC_OUTPUT = _obj(
    {
        "exit_code": {"type": "integer"},
        "stdout": {"type": "string", "maxLength": 65536},
        "stderr": {"type": "string", "maxLength": 65536},
        "timed_out": {"type": "boolean"},
    },
    ["exit_code", "timed_out"],
)

BUILTIN: tuple[ToolContract, ...] = (
    ToolContract(
        name="documents.search",
        version=1,
        category=ToolCategory.READ,
        risk=RiskLevel.LOW,
        side_effects=False,
        idempotent=True,
        required_permission="documents:read",
        timeout_seconds=10,
        input_schema=_obj(
            {
                "query": {"type": "string", "minLength": 1, "maxLength": 500},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10},
            },
            ["query"],
        ),
        output_schema=_obj({"hits": {"type": "array", "maxItems": 10, "items": _HIT}}, ["hits"]),
    ),
    # Ejecución en el sandbox (ADR-0051). Sin manejador hasta que las ejecuciones tengan proyecto y
    # workspace (Fábrica F1): un paso de estas herramientas se bloquea con `no_handler`.
    ToolContract(
        name="python.run",
        version=1,
        category=ToolCategory.EXECUTE,
        risk=RiskLevel.MEDIUM,
        side_effects=True,
        idempotent=False,
        required_permission="agents:run",
        timeout_seconds=120,
        input_schema=_obj(
            {
                "path": {"type": "string", "minLength": 1, "maxLength": 512},
                "args": {
                    "type": "array",
                    "maxItems": 16,
                    "items": {"type": "string", "maxLength": 256},
                },
            },
            ["path"],
        ),
        output_schema=_EXEC_OUTPUT,
    ),
    ToolContract(
        name="python.unittest",
        version=1,
        category=ToolCategory.EXECUTE,
        risk=RiskLevel.MEDIUM,
        side_effects=True,
        idempotent=False,
        required_permission="agents:run",
        timeout_seconds=120,
        input_schema=_obj({}, []),
        output_schema=_EXEC_OUTPUT,
    ),
)

# Herramienta de chat de un agente (`Agent.tools`, `agents.tools`) → herramienta del registro.
CHAT_TOOLS: dict[str, str] = {"documents": "documents.search"}


class ToolRegistry:
    """Contratos por nombre. Registrar valida los esquemas y rechaza duplicados."""

    def __init__(self, contracts: tuple[ToolContract, ...] = ()) -> None:
        self._tools: dict[str, ToolContract] = {}
        for contract in contracts:
            self.register(contract)

    def register(self, contract: ToolContract) -> None:
        if contract.name in self._tools:
            raise ToolError(f"Herramienta duplicada: {contract.name}")
        check_schema(contract.input_schema)
        check_schema(contract.output_schema)
        self._tools[contract.name] = contract

    def get(self, name: str) -> ToolContract:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolNotFoundError(name) from None

    def all(self) -> list[ToolContract]:
        return sorted(self._tools.values(), key=lambda c: c.name)

    def for_chat_tool(self, chat_tool: str) -> ToolContract:
        return self.get(CHAT_TOOLS[chat_tool])


REGISTRY = ToolRegistry(BUILTIN)
# Cada operación del ejecutor tiene contrato, y no hay contratos de ejecución sin operación.
if {c.name for c in BUILTIN if c.category is ToolCategory.EXECUTE} != set(OPERATIONS):
    raise RuntimeError("Operaciones del ejecutor y contratos de ejecución no coinciden")


# --- activación por organización y pasos -----------------------------------------------------


MCP_PREFIX = "mcp."


def get_contract(db: sqlite3.Connection, name: str) -> ToolContract:
    """Contrato integrado o de una herramienta MCP clasificada (M6b). Sin contrato, no existe."""
    if not name.startswith(MCP_PREFIX):
        return REGISTRY.get(name)
    row = db.execute(
        "SELECT contract_json FROM mcp_tools WHERE name = ? AND status = 'classified'", (name,)
    ).fetchone()
    if row is None:
        raise ToolNotFoundError(name)
    return ToolContract.model_validate_json(row["contract_json"])


def all_contracts(db: sqlite3.Connection) -> list[ToolContract]:
    mcp = [
        ToolContract.model_validate_json(r["contract_json"])
        for r in db.execute(
            "SELECT contract_json FROM mcp_tools WHERE status = 'classified' ORDER BY name"
        )
    ]
    return [*REGISTRY.all(), *mcp]


def default_enabled(contract: ToolContract) -> bool:
    """Sin efectos, activa. Con efectos o de un servidor MCP (código ajeno), desactivada."""
    return not contract.side_effects and not contract.name.startswith(MCP_PREFIX)


def is_enabled(db: sqlite3.Connection, organization_id: str, contract: ToolContract) -> bool:
    row = db.execute(
        "SELECT enabled FROM organization_tools WHERE organization_id = ? AND tool_name = ?",
        (organization_id, contract.name),
    ).fetchone()
    return default_enabled(contract) if row is None else bool(row["enabled"])


def set_enabled(
    db: sqlite3.Connection, organization_id: str, name: str, enabled: bool, user_id: str
) -> None:
    get_contract(db, name)  # solo herramientas con contrato
    db.execute(
        "INSERT INTO organization_tools (organization_id, tool_name, enabled, updated_by,"
        " updated_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)"
        " ON CONFLICT (organization_id, tool_name) DO UPDATE SET enabled = excluded.enabled,"
        " updated_by = excluded.updated_by, updated_at = excluded.updated_at",
        (organization_id, name, int(enabled), user_id),
    )


def inventory(db: sqlite3.Connection, organization_id: str) -> list[dict[str, Any]]:
    """Contratos del registro con su activación en la organización (una consulta)."""
    states = {
        r["tool_name"]: bool(r["enabled"])
        for r in db.execute(
            "SELECT tool_name, enabled FROM organization_tools WHERE organization_id = ?",
            (organization_id,),
        )
    }
    return [
        {
            **contract.model_dump(mode="json"),
            "enabled": states.get(contract.name, default_enabled(contract)),
            "default_enabled": default_enabled(contract),
        }
        for contract in all_contracts(db)
    ]


def step_spec(name: str, args: dict[str, Any], db: sqlite3.Connection | None = None) -> StepSpec:
    """Paso del motor para llamar a una herramienta. Valida la entrada ya aquí; los flags vienen
    del contrato. Solo se reintenta lo que no tiene efectos o es idempotente. Las herramientas
    MCP necesitan `db` para leer su contrato."""
    contract = get_contract(db, name) if db is not None else REGISTRY.get(name)
    validate(contract.input_schema, args)
    safe = not contract.side_effects or contract.idempotent
    return StepSpec(
        kind=STEP_PREFIX + contract.name,
        side_effects=contract.side_effects,
        idempotent=contract.idempotent,
        max_attempts=2 if safe else 1,
        input={"tool": contract.name, "version": contract.version, "args": args},
    )
