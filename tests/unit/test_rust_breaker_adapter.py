import sys
import types

from ai_gateway.breaker import CircuitBreaker
from ai_gateway.rust_breaker import optional_rust_breaker_factory


def test_optional_factory_falls_back_when_extension_is_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "nexaro_breaker", None)

    breaker = optional_rust_breaker_factory(2, 5.0, lambda: 10.0)

    assert isinstance(breaker, CircuitBreaker)


def test_optional_factory_uses_native_implementation_when_available(monkeypatch):
    class NativeBreaker:
        def __init__(self, threshold, cooldown_seconds, clock):
            self.arguments = (threshold, cooldown_seconds, clock)

    monkeypatch.setitem(
        sys.modules,
        "nexaro_breaker",
        types.SimpleNamespace(RustCircuitBreaker=NativeBreaker),
    )

    def clock():
        return 10.0

    breaker = optional_rust_breaker_factory(3, 7.5, clock)

    assert isinstance(breaker, NativeBreaker)
    assert breaker.arguments == (3, 7.5, clock)


def test_optional_factory_falls_back_when_native_construction_fails(monkeypatch):
    class BrokenNativeBreaker:
        def __init__(self, threshold, cooldown_seconds, clock):
            raise RuntimeError("native initialization failed")

    monkeypatch.setitem(
        sys.modules,
        "nexaro_breaker",
        types.SimpleNamespace(RustCircuitBreaker=BrokenNativeBreaker),
    )

    breaker = optional_rust_breaker_factory(2, 5.0, lambda: 10.0)

    assert isinstance(breaker, CircuitBreaker)
