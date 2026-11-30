"""Registro de modelos (APEX A3): lo que hay instalado, lo que el proveedor declara de cada uno y
lo que se ha medido al usarlo. Se calcula en cada consulta a partir de datos reales; no se guarda
ni se estima nada. Lo que no se sabe va como None.
"""

from __future__ import annotations

from typing import Any

from ai_gateway.errors import ProviderError
from ai_gateway.gateway import _canonical_model
from ai_gateway.usage import UsageStore
from nexaro_api.context import AppContext


async def collect(ctx: AppContext, days: int) -> dict[str, Any]:
    provider = ctx.provider
    describe = getattr(provider, "describe", None)
    routes: list[dict[str, Any]] = await describe() if describe is not None else []

    installed: dict[str, dict[str, Any]] = {}
    # Solo se sabe qué está instalado si algún proveedor respondió con su lista.
    listed = any(route.get("installed_models") is not None for route in routes)
    for route in routes:
        for model in route.get("installed_models") or []:
            installed.setdefault(_canonical_model(str(model["name"])), model)
    configured = {_canonical_model(r["model"]): r for r in routes}

    details_of = getattr(provider, "model_details", None)
    details = await details_of(list(installed)) if details_of and installed else None

    loaded: set[str] = set()
    lister = getattr(provider, "loaded_models", None)
    if lister is not None:
        try:
            loaded = {_canonical_model(m["name"]) for m in (await lister() or [])}
        except ProviderError:
            loaded = set()

    usage_by_model: dict[str, list[dict[str, Any]]] = {}
    for row in UsageStore(ctx.database).per_model(days):
        usage_by_model.setdefault(_canonical_model(row["model"]), []).append(row)

    names = sorted(set(installed) | set(configured) | set(usage_by_model))
    models = []
    for name in names:
        meta = installed.get(name, {})
        found = details.get(name) if details else None
        declared: dict[str, Any] = found if isinstance(found, dict) else {}
        config = configured.get(name)
        models.append(
            {
                # El nombre tal como lo lista el proveedor (sirve para desinstalarlo).
                "name": str(meta.get("name", name)),
                "installed": (name in installed) if listed else None,
                "configured": config is not None,
                "cloud": bool(config and config.get("cloud")),
                "loaded": name in loaded,
                "parameter_size": meta.get("parameter_size"),
                "quantization": meta.get("quantization"),
                "size_bytes": meta.get("size_bytes"),
                "context_length": declared.get("context_length"),
                "capabilities": declared.get("capabilities"),
                "family": declared.get("family"),
                "usage": usage_by_model.get(name, []),
            }
        )
    return {"days": days, "details_available": details is not None, "models": models}
