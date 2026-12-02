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
    QA = "qa"
    GITHUB = "github"


@dataclass(frozen=True)
class AgentRoute:
    role: AgentRole
    reason: str
    allowed_tools: tuple[str, ...]
    configured_tools: tuple[str, ...]
    blocked_tools: tuple[str, ...]


_PATTERNS: tuple[tuple[AgentRole, re.Pattern[str], str], ...] = (
    (
        AgentRole.GITHUB,
        re.compile(r"\b(github|pull request|\bpr\b|issue|branch|commit|release)\b", re.I),
        "La tarea requiere una operación de repositorio o colaboración.",
    ),
    (
        AgentRole.SECURITY_ENGINEER,
        re.compile(
            r"\b(owasp|seguridad|security|vulnerabil|prompt injection|hardening|pentest|cve)\w*",
            re.I,
        ),
        "La tarea requiere análisis o cambios de seguridad.",
    ),
    (
        AgentRole.QA,
        re.compile(r"\b(qa|test|tests|pytest|pruebas|verifica|regresi[oó]n|validaci[oó]n)\w*",
                   re.I),
        "La tarea se centra en pruebas o verificación.",
    ),
    (
        AgentRole.SOFTWARE_ENGINEER,
        re.compile(
            r"\b(implementa|implement|desarrolla|programa|c[oó]digo|refactor|bug|fix|"
            r"modifica|archivo|funci[oó]n|api|software)\w*",
            re.I,
        ),
        "La tarea requiere cambios de software.",
    ),
    (
        AgentRole.PLANNING,
        re.compile(r"\b(planifica|plan|roadmap|prioriza|desglosa|planificaci[oó]n)\w*",
                   re.I),
        "La tarea requiere planificación y descomposición.",
    ),
)


ROLE_TOOLS: dict[AgentRole, tuple[str, ...]] = {
    AgentRole.CONVERSATIONAL: (),
    AgentRole.PLANNING: (),
    AgentRole.SOFTWARE_ENGINEER: (
        "filesystem.read",
        "filesystem.list",
        "git.status",
        "git.diff",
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
    for role, pattern, reason in _PATTERNS:
        if pattern.search(clean):
            tools = ROLE_TOOLS[role]
            return AgentRoute(
                role=role,
                reason=reason,
                allowed_tools=tools,
                configured_tools=tuple(tool for tool in tools if tool in CONFIGURED_TOOLS),
                blocked_tools=tuple(tool for tool in tools if tool not in CONFIGURED_TOOLS),
            )
    return AgentRoute(
        role=AgentRole.CONVERSATIONAL,
        reason="No se detecta una tarea especializada.",
        allowed_tools=(),
        configured_tools=(),
        blocked_tools=(),
    )
