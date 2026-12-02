"""Selección local de modelos y análisis de tarea para NEXARO Router (ADR-0032).

La clasificación no llama a otro modelo, no usa red y no registra el texto del usuario.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from ai_gateway.gateway import model_installed

Task = Literal["coding", "writing", "reasoning", "general"]
Complexity = Literal["low", "medium", "high", "very_high"]
ROUTER_MODEL = "router"
ROUTER_TASKS: tuple[Task, ...] = ("coding", "writing", "reasoning", "general")
ROUTER_COMPLEXITIES: tuple[Complexity, ...] = ("low", "medium", "high", "very_high")

TEMPERATURE_BY_TASK: Mapping[Task, float] = {
    "coding": 0.2,
    "writing": 0.7,
    "reasoning": 0.3,
    "general": 0.5,
}


def temperature_for_task(task: Task) -> float:
    """Temperatura predeterminada del router; una elección manual siempre tiene prioridad."""
    return TEMPERATURE_BY_TASK[task]


_PATTERNS: tuple[tuple[Task, re.Pattern[str]], ...] = (
    (
        "coding",
        re.compile(
            r"\x60{3}|\b(code|c[oó]digo|coding|program(?:a|ar|aci[oó]n|ming)?|python|javascript|"
            r"typescript|java|sql|html|css|bug|debug|depura(?:r)?|traceback|script|"
            r"funci[oó]n|function|api|regex|terminal|powershell|docker|git|linux)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "writing",
        re.compile(
            r"\b(write|rewrite|redact[ae]?|redactar|draft|borrador|email|correo|carta|letter|"
            r"art[ií]culo|article|essay|ensayo|resume|resumir|resumen|summary|summarize|"
            r"traduc(?:e|ir)|translate|corrige el texto|proofread|tono|tone)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "reasoning",
        re.compile(
            r"\b(analy[sz]e|analysis|anali[zc]a(?:r)?|an[aá]lisis|compar(?:e|a|ar)|"
            r"eval[uú]a(?:r)?|evaluate|razona(?:r|miento)?|reason|estrategia|strategy|"
            r"arquitectura|architecture|trade-?offs|pros y contras|pros and cons|decisi[oó]n|"
            r"decision|investiga(?:r)?|research|auditor[ií]a|audit|diseña(?:r)?|design)\b",
            re.IGNORECASE,
        ),
    ),
)

DEFAULT_PREFERENCES: Mapping[Task, tuple[str, ...]] = {
    "coding": ("qwen2.5-coder", "deepseek-coder", "codellama", "qwen2.5", "gemma3"),
    "writing": ("llama3.2", "gemma3", "qwen2.5"),
    "reasoning": ("gemma3", "qwen2.5", "llama3.2"),
    "general": ("qwen2.5", "llama3.2", "gemma3"),
}
_COMPLEXITY_SIGNALS = re.compile(
    r"\b(architecture|arquitectura|refactor|migrate|migrar|audit|auditor[ií]a|"
    r"security|seguridad|integrate|integrar|compare|comparar|trade-?offs|"
    r"end-to-end|completo|completa|production|producci[oó]n|multi-?step|"
    r"varios archivos|multiple files|plan de implementaci[oó]n)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Routing:
    task: Task
    model: str | None
    reason: str
    complexity: Complexity = "low"
    candidates: tuple[str, ...] = ()

    @property
    def fallback(self) -> bool:
        return self.model is None

    def to_dict(self, default_model: str) -> dict[str, Any]:
        return {
            "task": self.task,
            "model": self.model or default_model,
            "fallback": self.fallback,
            "reason": self.reason,
            "complexity": self.complexity,
            "candidates": list(self.candidates),
        }


def classify_task(message: str) -> Task:
    """Clasifica por reglas; el código tiene prioridad sobre redacción."""
    for task, pattern in _PATTERNS:
        if pattern.search(message):
            return task
    return "general"


def analyze_complexity(message: str) -> Complexity:
    """Estimación heurística local; no realiza inferencia ni persiste el prompt."""
    words = len(message.split())
    score = 0
    if words >= 120:
        score += 1
    if words >= 350:
        score += 1
    connectors = re.findall(r"\b(and|y|además|also|then|después|luego)\b", message, re.I)
    if len(connectors) >= 3:
        score += 1
    if message.count(chr(96) * 3) >= 2 or len(message) >= 5000:
        score += 1
    if _COMPLEXITY_SIGNALS.search(message):
        score += 1
    if score >= 4:
        return "very_high"
    if score >= 2:
        return "high"
    if score == 1:
        return "medium"
    return "low"


def _family(name: str) -> str:
    return name.lower().split(":", 1)[0]


def _model_key(name: str) -> str:
    normalized = name.lower()
    return normalized if ":" in normalized else f"{normalized}:latest"


def select_model(
    message: str,
    installed: list[dict[str, Any]],
    overrides: Mapping[str, str] | None = None,
    *,
    task: Task | None = None,
    model_metadata: list[dict[str, Any]] | None = None,
) -> Routing:
    """Devuelve candidato principal y alternativas, todos instalados.

    Los overrides por tarea tienen prioridad, pero se ignoran si el modelo no está instalado.
    La lista de candidatos permite al gateway aplicar fallback automático en una fase posterior.
    """
    task = task or classify_task(message)
    complexity = analyze_complexity(message)
    names = [str(model["name"]) for model in installed if model.get("name")]
    metadata = {
        _model_key(str(item["name"])): item
        for item in (model_metadata or installed)
        if item.get("name")
    }

    def supports_chat(name: str) -> bool:
        item = metadata.get(_model_key(name), {})
        capabilities = item.get("capabilities")
        # Si el proveedor declara capacidades, no enviar chat a modelos solo de embeddings.
        # Si no las declara, se conserva el modelo sin atribuirle capacidades desconocidas.
        return (
            not isinstance(capabilities, list)
            or not capabilities
            or "completion" in capabilities
        )

    chat_names = [name for name in names if supports_chat(name)]
    configured = (overrides or {}).get(task)

    if configured and model_installed(configured, installed) and supports_chat(configured):
        override_order = [configured, *[name for name in chat_names if name != configured]]
        return Routing(
            task,
            configured,
            "Modelo configurado para esta tarea.",
            complexity,
            tuple(override_order[:8]),
        )

    preferences = DEFAULT_PREFERENCES[task]
    if complexity in ("high", "very_high"):
        preferences = {
            "coding": DEFAULT_PREFERENCES["coding"],
            "writing": ("gemma3", "llama3.2", "qwen2.5"),
            "reasoning": DEFAULT_PREFERENCES["reasoning"],
            "general": ("gemma3", "qwen2.5", "llama3.2"),
        }[task]

    ordered: list[str] = []
    preference_rank = {family: index for index, family in enumerate(preferences)}
    for family in preferences:
        matches = [name for name in chat_names if _family(name) == family]
        ordered.extend(name for name in matches if name not in ordered)

    # El proveedor no declara todas las capacidades en todas sus versiones. Solo se usan
    # valores explícitos: contexto suficiente y modelo ya cargado mejoran el orden; None
    # permanece neutral. La familia solo aporta una preferencia, nunca una capacidad.
    required_context = max(2048, (len(message) + 3) // 4 + 1024)

    def score(name: str) -> tuple[int, int, int]:
        item = metadata.get(_model_key(name), {})
        context = item.get("context_length")
        context_fit = int(not isinstance(context, int) or context >= required_context)
        loaded = int(item.get("loaded") is True)
        rank = preference_rank.get(_family(name), len(preferences))
        return context_fit, loaded, -rank

    ordered.sort(key=score, reverse=True)

    # Solo se enrutan automáticamente familias preferidas. Si ninguna está instalada,
    # el gateway conserva su cadena configurada en lugar de elegir por descarte.
    if ordered:
        return Routing(
            task,
            ordered[0],
            "Modelo instalado preferido para esta tarea.",
            complexity,
            tuple(ordered[:8]),
        )

    return Routing(
        task,
        None,
        "No hay un modelo preferido instalado: se usa el configurado.",
        complexity,
        (),
    )
