"""NEXARO Router: elige modelo por la temática de cada mensaje (ADR-0032, ADR-0049).

Tres piezas puras, sin red ni registro del texto:

1. `classify`: puntúa el mensaje con las señales de `router_rules.json` y devuelve la
   temática, una confianza (0-1) y, si la hay, una segunda temática (tarea mixta).
2. `rank`: puntúa cada modelo candidato (capacidad para la temática, calidad medida, latencia,
   memoria, coste y coste de cambiar de modelo) con pesos configurables, y descarta con motivo los
   que no pueden responder.
3. `route`: aplica las preferencias explícitas y devuelve la decisión con su cadena de respaldo.

Las reglas se comparten con el crate Rust `nexaro-router`; los fixtures de
`contracts/fixtures/router-cases.json` comprueban que ambos deciden igual. Python decide en
producción.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

Task = Literal[
    "cybersecurity",
    "coding",
    "data",
    "science",
    "research",
    "writing",
    "reasoning",
    "general",
]
ROUTER_MODEL = "router"  # valor del selector de modelo que activa el router

RULES_PATH = Path(__file__).with_name("router_rules.json")
RULES: dict[str, Any] = json.loads(RULES_PATH.read_text(encoding="utf-8"))

# Orden de desempate entre temáticas con la misma puntuación (el del archivo de reglas).
ROUTER_TASKS: tuple[Task, ...] = tuple(cast(list[Task], RULES["tasks"]))
TASK_NAMES: Mapping[str, str] = {
    "cybersecurity": "ciberseguridad",
    "coding": "programación",
    "data": "datos",
    "science": "ciencias",
    "research": "investigación",
    "writing": "redacción",
    "reasoning": "razonamiento",
    "general": "general",
}
LEVELS: Mapping[str, float] = RULES["levels"]
_DEFAULTS: Mapping[str, Any] = RULES["defaults"]
_WORD = r"(?<!\w)(?:{})(?!\w)"  # \w de Python = letras, dígitos y _ (igual que en Rust)


def _compile(signal: Mapping[str, Any]) -> re.Pattern[str]:
    pattern = str(signal["pattern"])
    if not signal.get("bare"):
        pattern = _WORD.format(pattern)
    return re.compile(pattern, re.IGNORECASE)


_SIGNALS: tuple[tuple[Task, int, re.Pattern[str]], ...] = tuple(
    (task, int(signal["weight"]), _compile(signal))
    for task in ROUTER_TASKS
    for signal in RULES["signals"].get(task, [])
)


# ---------------------------------------------------------------------------
# 1. Clasificación
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Classification:
    task: Task
    # 0-1: cuánto domina la temática ganadora y cuánta evidencia hay. Sin redondear: las
    # decisiones comparan el valor exacto (igual en Rust); solo se redondea al mostrarlo.
    confidence: float
    scores: Mapping[str, int] = field(default_factory=dict)
    secondary: Task | None = None  # tarea mixta: segunda temática con peso suficiente
    ambiguous: bool = False  # confianza bajo el umbral: la temática se trata como «general»
    guess: Task | None = None  # con `ambiguous`, la temática que habría ganado

    @property
    def mixed(self) -> bool:
        return self.secondary is not None


def _score(message: str) -> dict[str, int]:
    """Cada término distinto (sin distinguir mayúsculas) suma el peso de su señal. El texto se
    pasa antes a minúsculas Unicode completas: Python y Rust pliegan distinto algunas letras
    (la «İ» turca) con IGNORECASE, pero coinciden en `lower()` / `to_lowercase()`."""
    text = message.lower()
    scores: dict[str, int] = {}
    for task, weight, pattern in _SIGNALS:
        terms = {match.group(0) for match in pattern.finditer(text)}
        if terms:
            scores[task] = scores.get(task, 0) + weight * len(terms)
    return scores


def classify(
    message: str,
    *,
    threshold: float | None = None,
    task: Task | None = None,
) -> Classification:
    """Temática del mensaje. `task`: la experiencia ya la sabe (p. ej. Writing): confianza 1.
    Un término repetido cuenta una vez; el empate lo resuelve el orden de `ROUTER_TASKS`.
    Con confianza bajo el umbral la temática es «general» y la ganadora queda como `guess`."""
    if task is not None:
        return Classification(task, 1.0)
    threshold = float(_DEFAULTS["confidence_threshold"]) if threshold is None else threshold
    scores = _score(message)
    if not scores:
        return Classification("general", 1.0)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], ROUTER_TASKS.index(item[0])))
    top_task, top = cast(Task, ranked[0][0]), ranked[0][1]
    total = sum(scores.values())
    confidence = (top / total) * min(1.0, top / 3)
    secondary: Task | None = None
    if len(ranked) > 1:
        second_task, second = cast(Task, ranked[1][0]), ranked[1][1]
        if second >= int(_DEFAULTS["mixed_min_score"]) and second >= top * float(
            _DEFAULTS["mixed_ratio"]
        ):
            secondary = second_task
    if confidence < threshold:
        return Classification("general", confidence, scores, None, True, top_task)
    return Classification(top_task, confidence, scores, secondary)


def classify_task(message: str) -> Task:
    """Solo la temática (compatibilidad con ADR-0032)."""
    return classify(message).task


# ---------------------------------------------------------------------------
# 2. Candidatos y puntuación
# ---------------------------------------------------------------------------


def family(name: str) -> str:
    return name.lower().split(":", 1)[0]


@dataclass(frozen=True)
class ModelProfile:
    """Lo que el router sabe de un modelo instalado. Declarado (ficha del fabricante, en
    `router_rules.json`) y medido (proveedor y uso real) van separados; None = no se sabe."""

    name: str
    provider: str = "local"
    available: bool = True  # instalado y sin el circuito abierto
    declared: bool = False  # su familia está en el catálogo declarado
    levels: Mapping[str, str] = field(default_factory=dict)  # temática -> nivel declarado
    default_level: str = "capable"
    reasoning_trace: bool = False
    multimodal: bool = False
    context_window: int | None = None  # medido (Ollama) si se sabe; si no, declarado
    parameters_b: float | None = None  # medido (Ollama)
    loaded: bool | None = None  # medido: cargado ahora en memoria
    tokens_per_second: float | None = None  # medido: media observada
    cost_per_1k_tokens: float | None = None  # USD; None o 0 = local
    quality: Mapping[str, float] = field(default_factory=dict)  # medida por benchmark, 0-1

    def level(self, task: str) -> str:
        return self.levels.get(task, self.default_level)

    def suitability(self, task: str) -> float:
        return float(LEVELS[self.level(task)])


def declared_profile(name: str, **measured: Any) -> ModelProfile:
    """Perfil con lo declarado de su familia y lo medido que se pase."""
    entry = RULES["catalog"].get(family(name))
    if not isinstance(entry, dict):
        return ModelProfile(name=name, **measured)
    values: dict[str, Any] = {
        "declared": True,
        "levels": dict(entry.get("specialties", {})),
        "default_level": entry.get("default", "capable"),
        "reasoning_trace": bool(entry.get("reasoning_trace")),
        "multimodal": bool(entry.get("multimodal")),
        "context_window": entry.get("context_window"),
    }
    values.update({k: v for k, v in measured.items() if v is not None or k not in values})
    return ModelProfile(name=name, **values)


@dataclass(frozen=True)
class Weights:
    topic: float = float(_DEFAULTS["weights"]["topic"])
    quality: float = float(_DEFAULTS["weights"]["quality"])
    latency: float = float(_DEFAULTS["weights"]["latency"])
    memory: float = float(_DEFAULTS["weights"]["memory"])
    cost: float = float(_DEFAULTS["weights"]["cost"])
    switch: float = float(_DEFAULTS["weights"]["switch"])

    @classmethod
    def parse(cls, text: str) -> Weights:
        """`"topic=1,switch=0.3"` (configuración). Clave desconocida o valor negativo: error."""
        values: dict[str, float] = {}
        for part in filter(None, (p.strip() for p in text.split(","))):
            key, _, raw = part.partition("=")
            key = key.strip()
            if key not in cls.__dataclass_fields__:
                raise ValueError(f"Peso desconocido del router: {key}")
            value = float(raw)
            if value < 0:
                raise ValueError(f"Peso negativo del router: {key}")
            values[key] = value
        return cls(**values)


@dataclass(frozen=True)
class Scored:
    model: str
    score: float
    components: Mapping[str, float]


@dataclass(frozen=True)
class Discarded:
    model: str
    reason: str  # código estable (`DISCARD_REASONS`)


DISCARD_REASONS: Mapping[str, str] = {
    "unavailable": "No disponible (no instalado o en pausa tras varios fallos).",
    "reasoning_trace": (
        "Modelo de razonamiento con traza larga: no apto para respuesta interactiva."
    ),
    "too_large": "Demasiado grande para responder de forma interactiva en este equipo.",
    "context": "Su ventana de contexto no alcanza para esta conversación.",
}


def _components(
    profile: ModelProfile,
    classification: Classification,
    current: str | None,
    max_tps: float | None,
    max_params_b: float,
) -> dict[str, float]:
    share = float(_DEFAULTS["secondary_share"])
    topic = profile.suitability(classification.task)
    blend, other = (share, classification.secondary)
    if classification.guess is not None:  # mensaje ambiguo: cuenta a medias la temática probable
        blend, other = (float(_DEFAULTS["ambiguous_share"]), classification.guess)
    if other is not None:
        topic = (1 - blend) * topic + blend * profile.suitability(other)
    quality = profile.quality.get(classification.task, 0.5)
    loaded = 0.5 if profile.loaded is None else (1.0 if profile.loaded else 0.0)
    speed = profile.tokens_per_second / max_tps if profile.tokens_per_second and max_tps else 0.5
    memory = (
        1 - min(1.0, profile.parameters_b / max_params_b)
        if profile.parameters_b and max_params_b > 0
        else 0.5
    )
    cost = 1 / (1 + 100 * profile.cost_per_1k_tokens) if profile.cost_per_1k_tokens else 1.0
    return {
        "topic": topic,
        "quality": quality,
        "latency": 0.5 * loaded + 0.5 * speed,
        "memory": memory,
        "cost": cost,
        "switch": 1.0 if current is not None and model_key(profile.name) == current else 0.0,
    }


def model_key(name: str) -> str:
    """Nombre canónico (Ollama: `modelo` es `modelo:latest`)."""
    return name if ":" in name else f"{name}:latest"


def rank(
    candidates: Sequence[ModelProfile],
    classification: Classification,
    *,
    weights: Weights | None = None,
    current: str | None = None,
    needed_context: int | None = None,
    max_params_b: float | None = None,
    allow: frozenset[str] = frozenset(),
) -> tuple[list[Scored], list[Discarded]]:
    """Candidatos aptos de mayor a menor puntuación y descartados con su motivo. `allow`:
    modelos que el usuario o la configuración han pedido expresamente (no se descartan por
    tamaño ni por traza de razonamiento). Empates: el orden de `candidates`."""
    weights = weights or Weights()
    limit = float(_DEFAULTS["max_params_b"]) if max_params_b is None else max_params_b
    current = model_key(current) if current else None
    eligible: list[ModelProfile] = []
    discarded: list[Discarded] = []
    for profile in candidates:
        key = model_key(profile.name)
        if not profile.available:
            discarded.append(Discarded(profile.name, "unavailable"))
        elif profile.reasoning_trace and key not in allow:
            discarded.append(Discarded(profile.name, "reasoning_trace"))
        elif profile.parameters_b is not None and profile.parameters_b > limit and key not in allow:
            discarded.append(Discarded(profile.name, "too_large"))
        elif (
            needed_context is not None
            and profile.context_window is not None
            and needed_context > profile.context_window
        ):
            discarded.append(Discarded(profile.name, "context"))
        else:
            eligible.append(profile)
    speeds = [p.tokens_per_second for p in eligible if p.tokens_per_second]
    max_tps = max(speeds) if speeds else None
    scored = []
    for profile in eligible:
        parts = _components(profile, classification, current, max_tps, limit)
        total = sum(getattr(weights, name) * value for name, value in parts.items())
        scored.append(Scored(profile.name, total, parts))
    order = {s.model: i for i, s in enumerate(scored)}
    scored.sort(key=lambda s: (-s.score, order[s.model]))
    return scored, discarded


# ---------------------------------------------------------------------------
# 3. Decisión
# ---------------------------------------------------------------------------

REASONS: Mapping[str, str] = {
    "user_preference": "Tu preferencia para {task}.",
    "configured": "Modelo configurado para {task}.",
    "specialist": "Modelo especializado en {task}.",
    "best_match": "El más adecuado para {task} entre los instalados.",
    "kept": "Se mantiene el modelo de la conversación: sirve para {task} y conserva la caché.",
    "switched": "Cambio de modelo: es más adecuado para {task}.",
    "ambiguous_kept": "Mensaje ambiguo: se mantiene el modelo de la conversación.",
    "no_candidate": "No hay un modelo compatible instalado: se usa el configurado.",
}


@dataclass(frozen=True)
class Decision:
    classification: Classification
    model: str | None  # None: el modelo configurado con sus respaldos
    reason_code: str
    fallbacks: tuple[str, ...] = ()
    ranking: tuple[Scored, ...] = ()
    discarded: tuple[Discarded, ...] = ()
    previous: str | None = None

    @property
    def task(self) -> Task:
        return self.classification.task

    @property
    def reason(self) -> str:
        return REASONS[self.reason_code].format(task=TASK_NAMES[self.task])

    @property
    def switched(self) -> bool:
        return (
            self.previous is not None
            and self.model is not None
            and model_key(self.model) != model_key(self.previous)
        )

    def to_dict(self, default_model: str) -> dict[str, Any]:
        """Lo que se envía a la interfaz: decisión y motivo, sin el texto del mensaje."""
        c = self.classification
        return {
            "task": self.task,
            "confidence": round(c.confidence, 2),
            "ambiguous": c.ambiguous,
            "mixed": c.mixed,
            "secondary": c.secondary,
            "model": self.model or default_model,
            "fallback": self.model is None,
            "reason": self.reason,
            "reason_code": self.reason_code,
            "fallbacks": list(self.fallbacks),
            "switched": self.switched,
            "previous": self.previous,
            "candidates": [
                {"model": s.model, "score": round(s.score, 3)} for s in self.ranking[:4]
            ],
            "discarded": [
                {"model": d.model, "reason": DISCARD_REASONS[d.reason]} for d in self.discarded
            ],
        }


def _find(name: str | None, profiles: Sequence[ModelProfile]) -> ModelProfile | None:
    if not name:
        return None
    key = model_key(name)
    return next((p for p in profiles if model_key(p.name) == key), None)


def route(
    message: str,
    candidates: Sequence[ModelProfile],
    *,
    task: Task | None = None,
    current: str | None = None,
    preferences: Mapping[Task, str] | Mapping[str, str] | None = None,
    overrides: Mapping[str, str] | None = None,
    weights: Weights | None = None,
    threshold: float | None = None,
    needed_context: int | None = None,
    max_params_b: float | None = None,
    max_fallbacks: int | None = None,
) -> Decision:
    """Decisión de un turno. Precedencia: preferencia del usuario para la temática, modelo
    configurado para la temática y, si no, la mejor puntuación (que incluye el coste de cambiar
    de modelo). La cadena de respaldo son los siguientes de la clasificación."""
    classification = classify(message, threshold=threshold, task=task)
    chosen_task = classification.task
    allow = frozenset(
        model_key(name)
        for name in ((preferences or {}).get(chosen_task), (overrides or {}).get(chosen_task))
        if name
    )
    ranking, discarded = rank(
        candidates,
        classification,
        weights=weights,
        current=current,
        needed_context=needed_context,
        max_params_b=max_params_b,
        allow=allow,
    )
    limit = int(_DEFAULTS["max_fallbacks"]) if max_fallbacks is None else max_fallbacks
    usable = {model_key(s.model) for s in ranking}

    def decide(model: str, code: str) -> Decision:
        rest = tuple(s.model for s in ranking if model_key(s.model) != model_key(model))
        return Decision(
            classification,
            model,
            code,
            rest[: max(0, limit)],
            tuple(ranking),
            tuple(discarded),
            current,
        )

    for source, code in ((preferences, "user_preference"), (overrides, "configured")):
        wanted = _find((source or {}).get(chosen_task), candidates)
        if wanted is not None and model_key(wanted.name) in usable:
            return decide(wanted.name, code)
    if not ranking:
        return Decision(classification, None, "no_candidate", (), (), tuple(discarded), current)
    best = ranking[0]
    profile = _find(best.model, candidates)
    if current is not None and model_key(best.model) == model_key(current):
        code = "ambiguous_kept" if classification.ambiguous else "kept"
    elif current is not None:
        code = "switched"
    elif profile is not None and profile.level(chosen_task) == "specialist":
        code = "specialist"
    else:
        code = "best_match"
    return decide(best.model, code)


# ---------------------------------------------------------------------------
# Compatibilidad ADR-0032: elección sin estado de conversación (experiencias y API antigua)
# ---------------------------------------------------------------------------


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


def select_model(
    message: str,
    installed: list[dict[str, Any]],
    overrides: Mapping[str, str] | None = None,
    *,
    task: Task | None = None,
) -> Routing:
    """Elección solo con la lista de instalados (sin medidas ni conversación)."""
    profiles = [declared_profile(str(m["name"])) for m in installed if m.get("name")]
    decision = route(message, profiles, task=task, overrides=overrides)
    return Routing(decision.task, decision.model, decision.reason)
