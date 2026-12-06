"""Opt-in adapter for the optional Rust model router.

The regular AI Gateway continues to use the Python router. Callers must explicitly
set use_rust=True to try the native implementation. If the extension is not
installed or cannot be loaded, the adapter falls back to Python.
"""

import logging
from collections.abc import Mapping
from importlib import import_module
from typing import Any, cast

from ai_gateway.router import Routing, Task, classify_task, select_model

_NATIVE_MODULE = "nexaro_router_native"
_COMPARED_FIELDS = ("task", "model", "reason", "fallback")

logger = logging.getLogger("nexaro.router.shadow")
_unavailable_reported = False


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


def shadow_compare(
    python_routing: Routing,
    message: str,
    installed: list[dict[str, Any]],
    overrides: Mapping[str, str] | None = None,
    *,
    task: Task | None = None,
) -> None:
    """Run the Rust router beside an existing Python decision and log only the outcome.

    Never changes or raises into the caller's decision. Logs contain the compared field
    names and the Python task category, never the message, model inventory or user data.
    A missing extension is reported once per process, not on every request.
    """
    global _unavailable_reported
    if not native_available():
        if not _unavailable_reported:
            _unavailable_reported = True
            logger.warning("router_shadow_unavailable reason=extension_not_loaded")
        return
    try:
        rust_routing = select_model_with_optional_rust(
            message, installed, overrides, task=task, use_rust=True
        )
    except Exception as exc:  # A shadow failure must never affect the Python response.
        logger.warning("router_shadow_error error_type=%s", type(exc).__name__)
        return
    differing = [
        field
        for field in _COMPARED_FIELDS
        if getattr(python_routing, field) != getattr(rust_routing, field)
    ]
    logger.info("router_shadow_comparison match=%s", not differing)
    if differing:
        logger.warning(
            "router_shadow_mismatch fields=%s python_task=%s",
            ",".join(differing),
            python_routing.task,
        )
