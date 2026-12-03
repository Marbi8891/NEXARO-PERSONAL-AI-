"""Pruebas del registro de capacidades y de la autodescripción veraz."""

from products.personal_ai.self_awareness import (
    CAPABILITIES,
    capability_system_rules,
    public_capabilities,
)


def test_public_registry_contains_only_safe_capability_metadata() -> None:
    items = public_capabilities()
    assert len(items) == len(CAPABILITIES)
    assert all(set(item) == {"id", "name", "status", "description"} for item in items)
    serialized = repr(items).lower()
    for forbidden in ("ollama", "qwen", "sqlite", "postgres", "docker", "token", "password"):
        assert forbidden not in serialized


def test_registry_distinguishes_available_conditional_and_unavailable() -> None:
    statuses = {item.id: item.status for item in CAPABILITIES}
    assert statuses["conversation_context"] == "available"
    assert statuses["document_retrieval"] == "conditional"
    assert statuses["cross_conversation_memory"] == "unavailable"
    assert statuses["continuous_learning"] == "unavailable"
    assert statuses["web_browsing"] == "unavailable"
    assert statuses["command_execution"] == "unavailable"


def test_system_rules_prevent_false_learning_and_privacy_claims() -> None:
    prompt = capability_system_rules().lower()
    assert "no aprendo" in prompt
    assert "no equivale a memoria persistente" in prompt
    assert "no prometas privacidad absoluta" in prompt
    assert "no afirmes haber realizado una acción externa" in prompt


def test_document_retrieval_is_explicitly_conditional() -> None:
    item = next(item for item in CAPABILITIES if item.id == "document_retrieval")
    assert item.status == "conditional"
    assert "bm25" in item.description.lower()
    assert "permiso" in item.description.lower()


def test_all_agent_prompts_include_the_verified_capability_registry() -> None:
    from products.personal_ai.agents import AGENTS
    from products.personal_ai.prompts import build_system_prompt

    for agent_id in AGENTS:
        prompt = build_system_prompt(agent_id).lower()
        assert "no aprendo ni modifico mis parámetros automáticamente" in prompt
        assert "memoria persistente entre conversaciones" in prompt
        assert "no prometas privacidad absoluta" in prompt
        assert "consulta documental [conditional]" in prompt
