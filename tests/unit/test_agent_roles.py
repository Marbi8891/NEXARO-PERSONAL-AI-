"""Agent Router: selección de roles separados y herramientas habilitadas."""

import pytest

from products.agent_runtime.roles import AgentRole, route_task


@pytest.mark.parametrize(
    ("task", "role"),
    [
        ("Implementa el módulo de autenticación", AgentRole.SOFTWARE_ENGINEER),
        ("Audita OWASP y revisa prompt injection", AgentRole.SECURITY_ENGINEER),
        ("Ejecuta pytest y verifica regresiones", AgentRole.QA),
        ("Crea una pull request en GitHub", AgentRole.GITHUB),
        ("Investiga y contrasta las fuentes", AgentRole.RESEARCH),
        ("Planifica la siguiente fase", AgentRole.PLANNING),
        ("Explícame qué es una API", AgentRole.CONVERSATIONAL),
    ],
)
def test_routes_to_specialized_roles(task: str, role: AgentRole) -> None:
    assert route_task(task).role == role


def test_development_workflow_includes_planning_and_qa() -> None:
    route = route_task("Implementa un módulo y ejecuta pytest")
    assert route.role == AgentRole.SOFTWARE_ENGINEER
    assert route.workflow == (
        AgentRole.PLANNING,
        AgentRole.SOFTWARE_ENGINEER,
        AgentRole.QA,
    )


def test_github_tools_are_marked_blocked_until_adapter_exists() -> None:
    route = route_task("Crea una pull request en GitHub")
    assert route.allowed_tools
    assert not route.configured_tools
    assert route.blocked_tools == route.allowed_tools


def test_software_engineer_write_and_commit_tools_are_blocked() -> None:
    route = route_task("Implementa un módulo de autenticación")
    assert "filesystem.read" in route.configured_tools
    assert "filesystem.write" in route.blocked_tools
    assert "git.commit" in route.blocked_tools
