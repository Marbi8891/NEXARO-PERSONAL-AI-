"""Inventario de modelos para NEXARO Router (ADR-0049): qué hay instalado de verdad y qué se sabe de
cada modelo, separando lo DECLARADO por el fabricante (`router_rules.json`) de lo MEDIDO (lo que
informa el proveedor y lo observado al usarlo). Nada se inventa: lo que no se sabe va como None.

Coste por turno: la lista de instalados (como antes), los cargados (`/api/ps`, local) y, con
caché, los detalles declarados por el proveedor y el uso observado.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ai_gateway.errors import ProviderError
from ai_gateway.router import RULES, ModelProfile, declared_profile, family, model_key

_PARAMS = re.compile(r"^\s*([\d.]+)\s*([KMBT])\s*$", re.IGNORECASE)
_SCALE = {"K": 1e-6, "M": 1e-3, "B": 1.0, "T": 1e3}


def parameters_b(text: object) -> float | None:
    """«3.1B» → 3.1; «770M» → 0.77. None si Ollama no lo informa o no se entiende."""
    if not isinstance(text, str):
        return None
    found = _PARAMS.match(text)
    if found is None:
        return None
    return round(float(found.group(1)) * _SCALE[found.group(2).upper()], 3)


def load_quality(path: Path | None) -> dict[str, dict[str, float]] | None:
    """Calidad medida por benchmarks internos: {"modelo": {"temática": 0-1}}. Un archivo mal
    formado detiene el arranque con un error claro (configuración, no datos del usuario)."""
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: se esperaba un objeto {{modelo: {{temática: 0-1}}}}")
    result: dict[str, dict[str, float]] = {}
    for model, scores in data.items():
        if not isinstance(scores, dict):
            raise ValueError(f"{path}: «{model}» debe ser un objeto {{temática: 0-1}}")
        for task, value in scores.items():
            if task not in RULES["tasks"]:
                raise ValueError(f"{path}: temática desconocida «{task}»")
            if not isinstance(value, int | float) or not 0 <= value <= 1 or math.isnan(value):
                raise ValueError(f"{path}: la calidad de «{model}» en «{task}» debe ir de 0 a 1")
        result[str(model)] = {str(t): float(v) for t, v in scores.items()}
    return result


def build_profiles(
    installed: list[dict[str, Any]],
    *,
    provider: str = "local",
    default_model: str | None = None,
    loaded: list[dict[str, Any]] | None = None,
    details: Mapping[str, Mapping[str, Any] | None] | None = None,
    usage: list[dict[str, Any]] | None = None,
    paused: set[str] | None = None,
    quality: Mapping[str, Mapping[str, float]] | None = None,
    cost: Mapping[str, float] | None = None,
) -> list[ModelProfile]:
    """Perfiles de los modelos instalados, el configurado primero (desempata a su favor)."""
    loaded_keys = None if loaded is None else {model_key(str(m["name"])) for m in loaded}
    speed: dict[str, float] = {}
    for row in usage or []:
        tps = row.get("avg_tokens_per_second")
        if isinstance(tps, int | float) and tps > 0 and row.get("tps_samples"):
            speed[model_key(str(row["model"]))] = float(tps)
    paused_keys = {model_key(m) for m in paused or set()}
    profiles = []
    for item in installed:
        name = str(item.get("name") or "")
        if not name:
            continue
        key = model_key(name)
        found = (details or {}).get(name) or (details or {}).get(key) or {}
        context = found.get("context_length")
        profiles.append(
            declared_profile(
                name,
                provider=provider,
                available=key not in paused_keys,
                parameters_b=parameters_b(item.get("parameter_size")),
                loaded=None if loaded_keys is None else key in loaded_keys,
                tokens_per_second=speed.get(key),
                cost_per_1k_tokens=(cost or {}).get(key),
                quality=dict((quality or {}).get(key, {})),
                # Medido (lo que Ollama declara del archivo del modelo) antes que la ficha.
                **({"context_window": context} if isinstance(context, int) else {}),
            )
        )
    if default_model:
        wanted = model_key(default_model)
        profiles.sort(key=lambda p: model_key(p.name) != wanted)
    return profiles


def describe(profile: ModelProfile) -> dict[str, Any]:
    """Vista para la interfaz: declarado y medido por separado."""
    entry = RULES["catalog"].get(family(profile.name), {})
    return {
        "name": profile.name,
        "provider": profile.provider,
        "available": profile.available,
        "declared": {
            "known": profile.declared,
            "source": entry.get("source") if isinstance(entry, dict) else None,
            "specialties": {
                task: profile.level(task) for task in RULES["tasks"] if task != "general"
            },
            "general": profile.level("general"),
            "multimodal": profile.multimodal,
            "reasoning_trace": profile.reasoning_trace,
        },
        "measured": {
            "context_window": profile.context_window,
            "parameters_b": profile.parameters_b,
            "loaded": profile.loaded,
            "tokens_per_second": profile.tokens_per_second,
            "quality": dict(profile.quality) or None,
        },
        "cost_per_1k_tokens": profile.cost_per_1k_tokens,
    }


@dataclass
class _Cached:
    value: Any
    at: float


class ModelInventory:
    """Reúne lo que el router necesita del proveedor (Gateway) y del uso registrado. Los fallos
    del proveedor en datos opcionales (cargados, detalles) se tratan como «no se sabe»."""

    def __init__(
        self,
        provider: Any,
        usage: Callable[[], list[dict[str, Any]]] | None = None,
        *,
        quality: Mapping[str, Mapping[str, float]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        usage_ttl: float = 60.0,
        details_ttl: float = 600.0,
    ) -> None:
        self._provider = provider
        self._usage = usage
        self._quality = {model_key(k): dict(v) for k, v in (quality or {}).items()}
        self._clock = clock
        self._usage_ttl = usage_ttl
        self._details_ttl = details_ttl
        self._usage_cache: _Cached | None = None
        self._details: dict[str, _Cached] = {}

    async def _optional(self, method: str, *args: Any) -> Any:
        handler = getattr(self._provider, method, None)
        if handler is None:
            return None
        try:
            result: Awaitable[Any] = handler(*args)
            return await result
        except ProviderError:
            return None

    async def _model_details(self, names: list[str]) -> dict[str, Any]:
        now = self._clock()
        missing = [
            n
            for n in names
            if (c := self._details.get(n)) is None or now - c.at > self._details_ttl
        ]
        if missing:
            found = await self._optional("model_details", missing) or {}
            for name in missing:
                self._details[name] = _Cached(found.get(name), now)
        return {n: self._details[n].value for n in names if n in self._details}

    async def _observed(self) -> list[dict[str, Any]]:
        if self._usage is None:
            return []
        now = self._clock()
        if self._usage_cache is None or now - self._usage_cache.at > self._usage_ttl:
            rows = await asyncio.to_thread(self._usage)
            self._usage_cache = _Cached(rows, now)
        value: list[dict[str, Any]] = self._usage_cache.value
        return value

    async def profiles(self, info: Mapping[str, Any] | None = None) -> list[ModelProfile]:
        """Perfiles de los instalados. `info`: respuesta ya obtenida de `available_models()`.
        Proveedor caído o sin lista: ningún candidato (el router usa el modelo configurado)."""
        if info is None:
            info = await self._optional("available_models") or {}
        if not info.get("available"):
            return []
        installed: list[dict[str, Any]] = list(info.get("models") or [])
        names = [str(m["name"]) for m in installed if m.get("name")]
        loaded, details, observed = await asyncio.gather(
            self._optional("loaded_models"), self._model_details(names), self._observed()
        )
        states = getattr(self._provider, "paused_models", None)
        return build_profiles(
            installed,
            provider=str(info.get("provider") or "local"),
            default_model=info.get("default_model"),
            loaded=loaded,
            details=details,
            usage=observed,
            paused=set(states()) if states is not None else None,
            quality=self._quality,
        )
