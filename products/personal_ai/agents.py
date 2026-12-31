"""Agentes especializados de NEXARO Personal AI (ADR-0022).

Un agente es un perfil fijo: reglas que se añaden al prompt general, las herramientas que puede
usar y el tope de salida para código. Las herramientas las ejecuta el backend, no el modelo: el
usuario las activa y el backend comprueba que el agente las tiene y que el usuario tiene el
permiso que exigen.
"""

from dataclasses import dataclass
from typing import get_args

from products.personal_ai.prompts import AGENT_RULES, AgentId

# Herramienta → permiso de organización que exige.
TOOL_PERMISSIONS: dict[str, str] = {"documents": "documents:read"}


class AgentToolPolicyError(Exception):
    """El agente no puede usar una herramienta o la herramienta no tiene política registrada."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def permission_for_tool(agent_tools: frozenset[str], tool: str) -> str:
    """Política fail-closed: herramienta registrada y concedida explícitamente al agente."""
    permission = TOOL_PERMISSIONS.get(tool)
    if permission is None:
        raise AgentToolPolicyError("tool_not_registered")
    if tool not in agent_tools:
        raise AgentToolPolicyError("agent_without_tool")
    return permission


DOCUMENTS = frozenset({"documents"})


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    description: str
    tools: frozenset[str]
    # False: las preguntas de código usan el tope general, no el largo (respuestas breves).
    long_code_answers: bool = True

    def public(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "tools": sorted(self.tools),
        }


AGENTS: dict[str, Agent] = {
    agent.id: agent
    for agent in (
        Agent("general", "Asistente general", "Preguntas y tareas generales.", DOCUMENTS),
        Agent(
            "developer",
            "Desarrollador de software",
            "Diseño, escritura, revisión y depuración de código.",
            DOCUMENTS,
        ),
        Agent(
            "security",
            "Analista de ciberseguridad",
            "Riesgos, hardening, logs y vulnerabilidades, con enfoque defensivo.",
            DOCUMENTS,
        ),
        Agent(
            "research",
            "Asistente de investigación",
            "Investigar un tema y estructurar conclusiones citando tus documentos.",
            DOCUMENTS,
            long_code_answers=False,
        ),
        Agent(
            "writer",
            "NEXARO Writer",
            "Creación, edición y revisión de documentos con estilo natural y control de fidelidad.",
            DOCUMENTS,
            long_code_answers=False,
        ),
        Agent(
            "productivity",
            "Gestor de productividad",
            "Planificar, priorizar, dividir el trabajo en pasos y documentar proyectos.",
            DOCUMENTS,
            long_code_answers=False,
        ),
        Agent(
            "data",
            "Analista de datos",
            "Análisis de datos, consultas SQL y código de análisis.",
            DOCUMENTS,
        ),
        Agent(
            "devops",
            "Ingeniero DevOps",
            "Contenedores, CI/CD, despliegues y diagnóstico de infraestructura.",
            DOCUMENTS,
        ),
        # El código es cosa de «developer»: el arquitecto compara opciones y documenta decisiones.
        Agent(
            "architect",
            "Arquitecto de software",
            "Diseño de sistemas, comparación de opciones y decisiones (ADR).",
            DOCUMENTS,
            long_code_answers=False,
        ),
        # Sin documentos: trabaja sobre el ejercicio del estudiante (mínimo privilegio).
        Agent(
            "tutor",
            "Tutor de programación",
            "Te guía con pistas en vez de darte la solución.",
            frozenset(),
            long_code_answers=False,
        ),
        # Tutor de Python Learning Dashboard (ADR-0054). Mismo mínimo privilegio que el tutor:
        # sin documentos, solo el contexto de la lección que envía PLD.
        Agent(
            "milo",
            "Milo, tutor de PLD",
            "Tutor de Python Learning Dashboard: explica y da pistas progresivas.",
            frozenset(),
            long_code_answers=False,
        ),
    )
}

# El registro, los prompts y el tipo de la API no pueden desincronizarse.
assert set(AGENTS) == set(AGENT_RULES) == set(get_args(AgentId))


def get_agent(agent_id: str) -> Agent:
    return AGENTS[agent_id]


def public_agents() -> list[dict[str, object]]:
    return [agent.public() for agent in AGENTS.values()]
