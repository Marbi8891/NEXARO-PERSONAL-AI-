"""Selección determinista de roles y herramientas permitidas por tipo de tarea."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class AgentRole(str, Enum):
    CONVERSATIONAL = "conversational"
    PLANNING = "planning"
    SOFTWARE_ENGINEER = "software_engineer"
    SECURITY_ENGINEER = "security_engineer"
    RESEARCH = "research"
    QA = "qa"
    GITHUB = "github"


@dataclass(frozen=True)
class AgentRoute:
    role: AgentRole
    workflow: tuple[AgentRole, ...]
    reason: str
    allowed_tools: tuple[str, ...]
    configured_tools: tuple[str, ...]
    blocked_tools: tuple[str, ...]


_SECURITY = re.compile(
    r"\b(owasp|seguridad|security|vulnerabil|prompt injection|hardening|pentest|cve)\w*",
    re.I,
)
_CODING = re.compile(
    r"\b(implementa|implement|desarrolla|programa|c[oó]digo|refactor|bug|fix|"
    r"modifica|archivo|funci[oó]n|api|software)\w*",
    re.I,
)
_QA = re.compile(
    r"\b(qa|test|tests|pytest|pruebas|verifica|regresi[oó]n|validaci[oó]n)\w*",
    re.I,
)
_RESEARCH = re.compile(r"\\b(investiga|investigar|research|fuentes|evidencia|documenta)\\w*", re.I)
_GITHUB = re.compile(r"\b(github|pull request|\bpr\b|issue|branch|commit|release)\b", re.I)
_PLANNING = re.compile(
    r"\b(planifica|plan|roadmap|prioriza|desglosa|planificaci[oó]n)\w*", re.I
)


ROLE_TOOLS: dict[AgentRole, tuple[str, ...]] = {
    AgentRole.CONVERSATIONAL: (),
    AgentRole.PLANNING: (),
    AgentRole.SOFTWARE_ENGINEER: (
        "filesystem.read",
        "filesystem.list",
        "filesystem.write",
        "git.status",
        "git.diff",
        "git.commit",
        "testing.ruff",
        "testing.pytest",
    ),
    AgentRole.SECURITY_ENGINEER: (
        "filesystem.read",
        "filesystem.list",
        "git.status",
        "git.diff",
        "testing.ruff",
    ),
    AgentRole.RESEARCH: ("filesystem.read", "filesystem.list", "github.repository"),
    AgentRole.QA: (
        "filesystem.read",
        "filesystem.list",
        "git.status",
        "git.diff",
        "testing.ruff",
        "testing.pytest",
    ),
    AgentRole.GITHUB: ("github.repository", "github.branch", "github.pull_request"),
}

CONFIGURED_TOOLS = frozenset(
    {
        "filesystem.read",
        "filesystem.list",
        "git.status",
        "git.diff",
        "testing.ruff",
        "testing.pytest",
    }
)


def route_task(task: str) -> AgentRoute:
    clean = " ".join(task.split())
    has_security = bool(_SECURITY.search(clean))
    has_coding = bool(_CODING.search(clean))
    has_qa = bool(_QA.search(clean))
    has_github = bool(_GITHUB.search(clean))

    if has_security:
        role = AgentRole.SECURITY_ENGINEER
        workflow = (AgentRole.PLANNING, role, AgentRole.QA)
        reason = "La tarea requiere análisis o cambios de seguridad."
    elif has_coding:
        role = AgentRole.SOFTWARE_ENGINEER
        workflow = (AgentRole.PLANNING, role, AgentRole.QA)
        reason = "La tarea requiere cambios de software y verificación posterior."
    elif has_qa:
        role = AgentRole.QA
        workflow = (AgentRole.PLANNING, role)
        reason = "La tarea se centra en pruebas o verificación."
    elif has_github:
        role = AgentRole.GITHUB
        workflow = (AgentRole.PLANNING, role)
        reason = "La tarea requiere una operación de repositorio o colaboración."
    elif _RESEARCH.search(clean):
        role = AgentRole.RESEARCH
        workflow = (AgentRole.PLANNING, role)
        reason = "La tarea requiere recopilar y contrastar información."
    elif _PLANNING.search(clean):
        role = AgentRole.PLANNING
        workflow = (role,)
        reason = "La tarea requiere planificación y descomposición."
    else:
        role = AgentRole.CONVERSATIONAL
        workflow = (role,)
        reason = "No se detecta una tarea especializada."

    if has_github and role in (AgentRole.SOFTWARE_ENGINEER, AgentRole.SECURITY_ENGINEER):
        workflow = (*workflow, AgentRole.GITHUB)

    tools = ROLE_TOOLS[role]
    return AgentRoute(
        role=role,
        workflow=workflow,
        reason=reason,
        allowed_tools=tools,
        configured_tools=tuple(tool for tool in tools if tool in CONFIGURED_TOOLS),
        blocked_tools=tuple(tool for tool in tools if tool not in CONFIGURED_TOOLS),
    )
