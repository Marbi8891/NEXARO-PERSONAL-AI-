import pytest

from products.personal_ai.agents import (
    AgentToolPolicyError,
    permission_for_tool,
)


def test_registered_and_granted_tool_returns_required_permission() -> None:
    assert permission_for_tool(frozenset({"documents"}), "documents") == "documents:read"


def test_tool_not_granted_to_agent_is_denied() -> None:
    with pytest.raises(AgentToolPolicyError, match="agent_without_tool"):
        permission_for_tool(frozenset(), "documents")


def test_unregistered_tool_is_denied_by_default() -> None:
    with pytest.raises(AgentToolPolicyError, match="tool_not_registered"):
        permission_for_tool(frozenset({"shell"}), "shell")
