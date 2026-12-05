"""Opt-in factory for the optional Rust circuit-breaker implementation.

The gateway continues to use the Python implementation unless a caller explicitly
passes :func:`optional_rust_breaker_factory` as its breaker factory.
"""

from collections.abc import Callable
from importlib import import_module
from typing import cast

from ai_gateway.breaker import CircuitBreaker, CircuitBreakerProtocol

NativeBreakerFactory = Callable[
    [int, float, Callable[[], float]], CircuitBreakerProtocol
]


def optional_rust_breaker_factory(
    threshold: int,
    cooldown_seconds: float,
    clock: Callable[[], float],
) -> CircuitBreakerProtocol:
    """Create the Rust breaker when available; otherwise fall back to Python.

    Import and construction failures are safe fallback points because no breaker state
    has been used yet. Runtime errors are deliberately not swallowed: replacing a live
    native breaker could discard its state and produce different admission decisions.
    """
    try:
        native_module = import_module("nexaro_breaker")
        native_factory = cast(
            NativeBreakerFactory, native_module.__dict__["RustCircuitBreaker"]
        )
    except (ImportError, OSError, AttributeError):
        return CircuitBreaker(threshold, cooldown_seconds, clock)

    try:
        return native_factory(threshold, cooldown_seconds, clock)
    except Exception:
        return CircuitBreaker(threshold, cooldown_seconds, clock)
