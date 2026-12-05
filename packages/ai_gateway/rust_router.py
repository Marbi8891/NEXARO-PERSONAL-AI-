"""Opt-in adapter for the optional Rust model router.

The regular AI Gateway continues to use the Python router. Callers must explicitly
set use_rust=True to try the native implementation. If the extension is not
installed or cannot be loaded, the adapter falls back to Python.
"""

from collections.abc import Mapping
from importlib import import_module
from typing import Any, cast

from ai_gateway.router import Routing, Task, classify_task, select_model

_NATIVE_MODULE = "nexaro_router_native"


def _native_module() -> Any | None:
    try:
        return import_module(_NATIVE_MODULE)
    except (ImportError, OSError, AttributeError):
        return None


def native_available() -> bool:
    """Return whether the optional PyO3 extension can be imported."""
    return _native_module() is not None


def classify_task_with_optional_rust(message: str, *, use_rust: bool = False) -> Task:
    """Classify with Rust only when explicitly requested and the extension is available."""
    if not use_rust:
        return classify_task(message)
    native = _native_module()
    if native is None:
        return classify_task(message)
    result = native.classify_task(message)
    if result not in {"coding", "writing", "reasoning", "general"}:
        raise ValueError(f"Native router returned an unknown task: {result!r}")
    return cast(Task, result)


def select_model_with_optional_rust(
    message: str,
    installed: list[dict[str, Any]],
    overrides: Mapping[str, str] | None = None,
    *,
    task: Task | None = None,
    use_rust: bool = False,
) -> Routing:
    """Select a model using Rust on explicit opt-in; otherwise use the Python router.

    Runtime errors from a successfully loaded native extension are not swallowed.
    Falling back after execution starts could conceal a parity or implementation defect.
    """
    if not use_rust:
        return select_model(message, installed, overrides, task=task)

    native = _native_module()
    if native is None:
        return select_model(message, installed, overrides, task=task)

    installed_names = [str(item["name"]) for item in installed if item.get("name")]
    native_select = cast(Any, native.select_model_native)
    native_task, model, reason, fallback = native_select(
        message,
        installed_names,
        dict(overrides) if overrides is not None else None,
        task,
    )
    if native_task not in {"coding", "writing", "reasoning", "general"}:
        raise ValueError(f"Native router returned an unknown task: {native_task!r}")
    result = Routing(cast(Task, native_task), model, reason)
    if result.fallback is not fallback:
        raise ValueError("Native router returned an inconsistent fallback flag")
    return result
