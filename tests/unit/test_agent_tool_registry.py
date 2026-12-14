"""Registro de herramientas (Enterprise M6): contratos, validación y pasos del motor."""

from typing import Any

import pytest

from products.agent_runtime import tools
from products.agent_runtime.contracts import RiskLevel, ToolCategory, ToolContract
from products.agent_runtime.operations import OPERATIONS
from products.personal_ai.agents import AGENTS, TOOL_PERMISSIONS

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "q": {"type": "string", "minLength": 1, "maxLength": 5},
        "n": {"type": "integer", "minimum": 1, "maximum": 3},
        "tags": {"type": "array", "maxItems": 2, "items": {"type": "string", "enum": ["a", "b"]}},
        "flag": {"type": "boolean"},
    },
    "required": ["q"],
}


def contract(**overrides: Any) -> ToolContract:
    data: dict[str, Any] = {
        "name": "demo.read",
        "version": 1,
        "category": ToolCategory.READ,
        "risk": RiskLevel.LOW,
        "side_effects": False,
        "idempotent": True,
        "required_permission": "documents:read",
        "timeout_seconds": 1,
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
    }
    return ToolContract(**{**data, **overrides})


def test_valid_input_passes() -> None:
    tools.validate(SCHEMA, {"q": "hola", "n": 2, "tags": ["a"], "flag": True})


@pytest.mark.parametrize(
    ("value", "error"),
    [
        ({}, "falta q"),
        ({"q": ""}, "longitud"),
        ({"q": "demasiado"}, "longitud"),
        ({"q": "x", "n": 0}, "fuera de rango"),
        ({"q": "x", "n": True}, "se esperaba integer"),  # un booleano no es un número
        ({"q": "x", "n": 1.5}, "se esperaba integer"),
        ({"q": "x", "tags": ["c"]}, "no permitido"),
        ({"q": "x", "tags": ["a", "b", "a"]}, "demasiados"),
        ({"q": "x", "otro": 1}, "campo no permitido otro"),  # cerrado por defecto
        ({"q": 3}, "$.q: se esperaba string"),
        ([], "se esperaba object"),
    ],
)
def test_invalid_input_is_rejected_with_its_path(value: Any, error: str) -> None:
    with pytest.raises(tools.ToolError, match=error.replace("$", r"\$")):
        tools.validate(SCHEMA, value)


def test_unsupported_schema_keywords_are_rejected_on_register() -> None:
    """Un `pattern` que nadie comprueba sería una restricción falsa."""
    registry = tools.ToolRegistry()
    bad = {"type": "object", "properties": {"q": {"type": "string", "pattern": "^a"}}}
    with pytest.raises(tools.ToolError, match="no soportadas"):
        registry.register(contract(input_schema=bad))
    registry.register(contract())
    with pytest.raises(tools.ToolError, match="duplicada"):
        registry.register(contract())


def test_builtin_registry_is_consistent_with_existing_policy() -> None:
    names = {c.name for c in tools.REGISTRY.all()}
    # Cada herramienta de chat tiene contrato con el mismo permiso que ya exige el chat.
    for chat, permission in TOOL_PERMISSIONS.items():
        assert tools.REGISTRY.for_chat_tool(chat).required_permission == permission
    agent_tools = {t for agent in AGENTS.values() for t in agent.tools}
    assert agent_tools <= set(tools.CHAT_TOOLS)
    # Cada operación del ejecutor tiene contrato de ejecución con efectos.
    for operation in OPERATIONS:
        assert operation in names
        executable = tools.REGISTRY.get(operation)
        assert executable.category is ToolCategory.EXECUTE and executable.side_effects


def test_step_spec_takes_flags_from_the_contract_and_validates_input() -> None:
    read = tools.step_spec("documents.search", {"query": "vacaciones"})
    assert read.kind == "tool:documents.search" and not read.side_effects
    assert read.max_attempts == 2
    assert read.input == {"tool": "documents.search", "version": 1, "args": {"query": "vacaciones"}}
    run = tools.step_spec("python.unittest", {})
    assert run.side_effects and not run.idempotent and run.max_attempts == 1
    with pytest.raises(tools.ToolError):
        tools.step_spec("documents.search", {"query": "x", "limit": 50})
    with pytest.raises(tools.ToolNotFoundError):
        tools.step_spec("shell.exec", {})


def test_tools_with_effects_start_disabled() -> None:
    assert tools.default_enabled(tools.REGISTRY.get("documents.search"))
    assert not tools.default_enabled(tools.REGISTRY.get("python.run"))
