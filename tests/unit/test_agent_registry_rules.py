"""Reglas puras del registro de agentes (Enterprise M2)."""

import json
from pathlib import Path

import pytest

from products.agent_runtime import registry
from products.agent_runtime.contracts import ExecutionLimits, ToolCategory
from products.personal_ai.agents import AGENTS


def test_every_builtin_tool_has_a_category() -> None:
    """Si se añade una herramienta de chat sin categoría, los agentes que la usan no se pueden
    registrar: este test avisa antes."""
    tools = {tool for agent in AGENTS.values() for tool in agent.tools}
    assert tools <= set(registry.TOOL_CATEGORIES)


def test_supervisor_rejects_tools_with_effects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(registry.TOOL_CATEGORIES, "write_file", ToolCategory.WRITE)
    with pytest.raises(registry.RegistryValidationError, match="supervisor"):
        registry.validate_enterprise_fields({"role": "supervisor"}, ["write_file"])
    assert registry.validate_enterprise_fields({"role": "worker"}, ["write_file"])
    assert registry.validate_enterprise_fields({"role": "supervisor"}, ["documents"])


def test_unknown_tool_is_rejected() -> None:
    with pytest.raises(registry.RegistryValidationError, match="sin categoría"):
        registry.validate_enterprise_fields({}, ["shell"])


def test_defaults_match_the_migration_backfill() -> None:
    """El JSON de límites que escribe la migración es el de ExecutionLimits() por defecto."""
    root = Path(registry.__file__).resolve().parents[2]
    migrations = root / "packages/nexaro_core/database/migrations"
    sql = next((migrations / "sqlite").glob("*_agent_registry.sql"))
    expected = json.dumps(
        ExecutionLimits().model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    assert f"'{expected}'" in sql.read_text(encoding="utf-8")
    clean = registry.validate_enterprise_fields({}, [])
    assert clean["autonomy_level"] == 2 and clean["role"] == "worker"


def test_behaviour_ignores_order_of_lists() -> None:
    base = {
        "role": "worker",
        "base_agent": "general",
        "instructions": "",
        "model": None,
        "autonomy_level": 2,
        "execution_limits": ExecutionLimits().model_dump(mode="json"),
    }
    a = registry.behaviour({**base, "tools": ["b", "a"], "capabilities": ["y", "x"]})
    b = registry.behaviour({**base, "tools": ["a", "b"], "capabilities": ["x", "y"]})
    assert a == b



def test_prompt_architect_is_registered_as_a_builtin_agent() -> None:
    from products.personal_ai.agents import get_agent
    from products.personal_ai.prompts import AGENT_RULES, build_system_prompt

    agent = get_agent("prompt_architect")
    assert agent.name == "PROMPT ARCHITECT"
    assert agent.tools == frozenset()
    prompt = build_system_prompt("prompt_architect")
    assert "AGENTE PROMPT ARCHITECT" in prompt
    assert "\\\\n" not in prompt
    assert "claridad 20" in AGENT_RULES["prompt_architect"]
    assert "MULTI-MODEL" in AGENT_RULES["prompt_architect"]
