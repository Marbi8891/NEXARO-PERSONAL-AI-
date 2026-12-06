"""Selección determinista de modelos por temática (NEXARO Router)."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from ai_gateway.gateway import model_installed

Task = Literal[
    "cybersecurity",
    "coding",
    "data",
    "science",
    "research",
    "reasoning",
    "writing",
    "general",
]
ROUTER_MODEL = "router"
ROUTER_TASKS: tuple[Task, ...] = (
    "cybersecurity",
    "coding",
    "data",
    "science",
    "research",
    "reasoning",
    "writing",
    "general",
)

# Seguridad precede a términos técnicos generales como Python, SQL y Linux.
_PATTERNS: tuple[tuple[Task, re.Pattern[str]], ...] = (
    (
        "cybersecurity",
        re.compile(
            r"\b(ciberseguridad|cybersecurity|pentest(?:ing)?|red team|blue team|"
            r"vulnerabil(?:idad|ity)|exploit|sql injection|sqli|xss|csrf|ssrf|inyección|"
            r"malware|ransomware|forense|forensics|osint|nmap|wireshark|metasploit|"
            r"burp suite|owasp|cve-\d{4}-\d+)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "coding",
        re.compile(
            r"\x60{3}|\b(code|código|coding|program(?:a|ar|ación|ming)?|python|javascript|"
            r"typescript|java|sql|html|css|bug|debug|depurar|traceback|script|función|"
            r"function|api|regex|terminal|powershell|docker|git|linux|refactor(?:iza|ing)?|"
            r"implementa(?:r)?|algoritmo)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "data",
        re.compile(
            r"\b(csv|excel|spreadsheet|dataset|dataframe|pandas|datos|analítica de datos|"
            r"visualización|dashboard|gráfica|estadística)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "science",
        re.compile(
            r"\b(matemática|matemáticas|cálculo|álgebra|geometría|física|química|biología|"
            r"ciencia|científico|ecuación|teorema|relatividad|cuántica)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "research",
        re.compile(
            r"\b(investiga(?:r|ción)?|research|fuentes|bibliografía|estado del arte|"
            r"revisión bibliográfica|paper|artículo científico)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "writing",
        re.compile(
            r"\b(write|rewrite|redact[ae]?|redactar|draft|borrador|email|correo|carta|"
            r"letter|artículo|article|essay|ensayo|resume|resumir|resumen|summary|"
            r"summarize|traduc(?:e|ir)|translate|corrige el texto|proofread|tono|tone)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "reasoning",
        re.compile(
            r"\b(analy[sz]e|analysis|analiza(?:r)?|análisis|compar(?:e|a|ar)|evalúa(?:r)?|"
            r"evaluate|razona(?:r|miento)?|reason|estrategia|strategy|arquitectura|"
            r"architecture|trade-?offs|pros y contras|pros and cons|decisión|decision|"
            r"planifica(?:r)?|valora(?:r)?)\b",
            re.IGNORECASE,
        ),
    ),
)

DEFAULT_PREFERENCES: Mapping[Task, tuple[str, ...]] = {
    "cybersecurity": ("qwen2.5", "gemma3", "llama3.2"),
    "coding": ("qwen2.5-coder", "deepseek-coder", "codellama", "qwen2.5"),
    "data": ("qwen2.5-coder", "qwen2.5", "gemma3", "llama3.2"),
    "science": ("qwen2.5", "gemma3", "llama3.2"),
    "research": ("gemma3", "qwen2.5", "llama3.2"),
    "reasoning": ("gemma3", "qwen2.5", "llama3.2"),
    "writing": ("llama3.2", "gemma3", "qwen2.5"),
    "general": ("qwen2.5", "llama3.2", "gemma3"),
}


@dataclass(frozen=True)
class Routing:
    task: Task
    model: str | None
    reason: str

    @property
    def fallback(self) -> bool:
        return self.model is None

    def to_dict(self, default_model: str) -> dict[str, Any]:
        return {
            "task": self.task,
            "model": self.model or default_model,
            "fallback": self.fallback,
            "reason": self.reason,
        }


def classify_task(message: str) -> Task:
    for task, pattern in _PATTERNS:
        if pattern.search(message):
            return task
    return "general"


def _family(name: str) -> str:
    return name.lower().split(":", 1)[0]


def select_model(
    message: str,
    installed: list[dict[str, Any]],
    overrides: Mapping[str, str] | None = None,
    *,
    task: Task | None = None,
) -> Routing:
    """Elige el modelo preferido instalado para el tema de este mensaje."""
    task = task or classify_task(message)
    names = [str(model["name"]) for model in installed if model.get("name")]
    configured = (overrides or {}).get(task)
    if configured and model_installed(configured, installed):
        return Routing(task, configured, "Modelo configurado para esta temática.")
    for family in DEFAULT_PREFERENCES[task]:
        match = next((name for name in names if _family(name) == family), None)
        if match:
            return Routing(task, match, "Modelo instalado preferido para esta temática.")
    return Routing(task, None, "No hay un modelo preferido instalado: se usa el configurado.")
