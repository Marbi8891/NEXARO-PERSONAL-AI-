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
    # Por proveedor: solo se sabe que un modelo NO está instalado si su proveedor dio su lista.
    listed = {r["provider"] for r in routes if r.get("installed_models") is not None}
    for route in routes:
        for model in route.get("installed_models") or []:
            installed.setdefault(_canonical_model(str(model["name"])), model)
    # El inventario unificado reutiliza la caché TTL del gateway y evita repetir /api/show y /api/ps.
    capability_loader = getattr(provider, "model_capabilities", None)
    capability_inventory = await capability_loader() if capability_loader is not None else None
    capability_models = {
        _canonical_model(str(model["name"])): model
        for model in (capability_inventory or {}).get("models", [])
        if model.get("name")
    }
    for name, model in capability_models.items():
        installed.setdefault(name, model)

    # Un mismo modelo puede estar en varias rutas (proveedores distintos): se guardan todas.
    configured: dict[str, list[dict[str, Any]]] = {}
    for route in routes:
        configured.setdefault(_canonical_model(route["model"]), []).append(route)

    details: dict[str, dict[str, Any] | None] | None = None
    if capability_inventory is None:
        details_of = getattr(provider, "model_details", None)
        details = await details_of(list(installed)) if details_of and installed else None

    # None: no se sabe (el proveedor no informa o no respondió), no «no está cargado».
    loaded: set[str] | None = None
    if capability_inventory is not None and capability_inventory.get("loaded_available"):
        loaded = {
            name for name, model in capability_models.items() if model.get("loaded") is True
        }
    elif capability_inventory is None:
        lister = getattr(provider, "loaded_models", None)
        if lister is not None:
            try:
                found_loaded = await lister()
            except ProviderError:
                found_loaded = None
            if found_loaded is not None:
                loaded = {_canonical_model(m["name"]) for m in found_loaded}

    usage_by_model: dict[str, list[dict[str, Any]]] = {}
    for row in UsageStore(ctx.database).per_model(days):
        usage_by_model.setdefault(_canonical_model(row["model"]), []).append(row)

    names = sorted(set(installed) | set(configured) | set(usage_by_model))
    models = []
    for name in names:
        meta = installed.get(name, {})
        found = capability_models.get(name) if capability_inventory is not None else (
            details.get(name) if details else None
        )
        declared: dict[str, Any] = found if isinstance(found, dict) else {}
        configs = configured.get(name, [])
        providers = {r["provider"] for r in usage_by_model.get(name, [])}
        providers |= {c["provider"] for c in configs}
        if name in installed:
            is_installed: bool | None = True
        elif providers and providers <= listed:
            is_installed = False
        else:
            is_installed = None
        models.append(
            {
                # El nombre tal como lo lista el proveedor (sirve para desinstalarlo).
                "name": str(meta.get("name", name)),
                "installed": is_installed,
                "configured": bool(configs),
                "cloud": any(c.get("cloud") for c in configs),
                "loaded": None if loaded is None else name in loaded,
                "parameter_size": meta.get("parameter_size"),
                "quantization": meta.get("quantization"),
                "size_bytes": meta.get("size_bytes"),
                "context_length": declared.get("context_length"),
                "capabilities": declared.get("capabilities"),
                "family": declared.get("family"),
                "usage": usage_by_model.get(name, []),
            }
        )
    details_available = (
        bool(capability_inventory and capability_inventory.get("details_available"))
        if capability_inventory is not None
        else details is not None
    )
    return {"days": days, "details_available": details_available, "models": models}
