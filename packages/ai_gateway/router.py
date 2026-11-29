"""Selección de modelo según la tarea (NEXARO Router, ADR-0032).

Clasifica el mensaje con reglas locales (sin modelo, sin red, sin registrar el texto) y elige,
entre los modelos INSTALADOS, uno preferido para esa tarea. Si no hay ninguno, devuelve None:
el gateway usa entonces el modelo configurado con sus respaldos, igual que «Automático».
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from ai_gateway.gateway import model_installed

Task = Literal["coding", "writing", "reasoning", "general"]
ROUTER_MODEL = "router"  # valor del selector de modelo que activa el router
ROUTER_TASKS: tuple[Task, ...] = ("coding", "writing", "reasoning", "general")

# Orden de evaluación: un mensaje con código es «coding» aunque también pida redactar.
_PATTERNS: tuple[tuple[Task, re.Pattern[str]], ...] = (
    (
        "coding",
        re.compile(
            r"```|\b(code|c[oó]digo|coding|program(?:a|ar|aci[oó]n|ming)?|python|javascript|"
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
            r"decision|investiga(?:r)?|research)\b",
            re.IGNORECASE,
        ),
    ),
)

# Familias preferidas por tarea, en orden. Se comparan sin la etiqueta («qwen2.5-coder:3b» →
# «qwen2.5-coder»). Sustituibles por tarea con NEXARO_ROUTER_MODEL_<TAREA>.
DEFAULT_PREFERENCES: Mapping[Task, tuple[str, ...]] = {
    "coding": ("qwen2.5-coder", "deepseek-coder", "codellama"),
    "writing": ("llama3.2", "gemma3", "qwen2.5"),
    "reasoning": ("gemma3", "qwen2.5", "llama3.2"),
    "general": ("qwen2.5", "llama3.2", "gemma3"),
}


@dataclass(frozen=True)
class Routing:
    task: Task
    model: str | None  # None: modelo configurado (con respaldos)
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
    """`overrides`: modelo exacto por tarea (configuración). Solo se usa si está instalado.
    `task`: la experiencia ya sabe la tarea (Writing: redacción); si no, se clasifica."""
    task = task or classify_task(message)
    names = [str(m["name"]) for m in installed if m.get("name")]
    configured = (overrides or {}).get(task)
    if configured and model_installed(configured, installed):
        return Routing(task, configured, "Modelo configurado para esta tarea.")
    for family in DEFAULT_PREFERENCES[task]:
        match = next((n for n in names if _family(n) == family), None)
        if match:
            return Routing(task, match, "Modelo instalado preferido para esta tarea.")
    return Routing(task, None, "No hay un modelo preferido instalado: se usa el configurado.")
