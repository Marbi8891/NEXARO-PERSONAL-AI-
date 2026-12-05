"""Opt-in factory for the optional Rust circuit-breaker implementation.

The gateway continues to use the Python implementation unless a caller explicitly
passes :func:`optional_rust_breaker_factory` as its breaker factory.
"""

from collections.abc import Callable

from ai_gateway.breaker import CircuitBreaker, CircuitBreakerProtocol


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
        from nexaro_breaker import RustCircuitBreaker
    except (ImportError, OSError):
        return CircuitBreaker(threshold, cooldown_seconds, clock)

    try:
        return RustCircuitBreaker(threshold, cooldown_seconds, clock)
    except Exception:
        return CircuitBreaker(threshold, cooldown_seconds, clock)
