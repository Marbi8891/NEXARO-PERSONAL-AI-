import json
from pathlib import Path

import pytest

from ai_gateway.breaker import CircuitBreaker

nexaro_breaker = pytest.importorskip(
    "nexaro_breaker", reason="Native extension is built in the dedicated Rust workflow"
)


class Clock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


FIXTURE = Path(__file__).parents[2] / "contracts" / "fixtures" / "breaker-cases.json"


def test_native_breaker_matches_python_on_shared_fixture():
    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]

    for case in cases:
        clock = Clock(case["initial_time"])
        native = nexaro_breaker.RustCircuitBreaker(
            case["threshold"], case["cooldown_seconds"], clock
        )
        python = CircuitBreaker(case["threshold"], case["cooldown_seconds"], clock)

        for index, action in enumerate(case["actions"]):
            op = action["op"]
            if op == "advance":
                clock.value += action["seconds"]
                native_result = python_result = None
            elif op == "allow":
                native_result = native.allow()
                python_result = python.allow()
            elif op == "failure":
                native.failure()
                python.failure()
                native_result = python_result = None
            elif op == "success":
                native.success()
                python.success()
                native_result = python_result = None
            elif op == "abandon":
                native.abandon_probe()
                python.abandon_probe()
                native_result = python_result = None
            elif op == "state":
                native_result = native.state
                python_result = python.state
            else:
                raise AssertionError(f"Unknown fixture action: {op}")

            assert native_result == python_result, f"{case['name']} action {index}"
            if "expected" in action:
                assert native_result == action["expected"], f"{case['name']} action {index}"
            assert native.failures == python.failures, (
                f"{case['name']} failures after action {index}"
            )


def test_native_breaker_rejects_zero_threshold():
    with pytest.raises(ValueError, match="threshold"):
        nexaro_breaker.RustCircuitBreaker(0, 30.0, Clock(100.0))


def test_native_breaker_rejects_threshold_above_u32():
    with pytest.raises(OverflowError):
        nexaro_breaker.RustCircuitBreaker(4_294_967_296, 30.0, Clock(100.0))


def test_native_breaker_releases_a_probe_after_abandon():
    clock = Clock(100.0)
    breaker = nexaro_breaker.RustCircuitBreaker(1, 0.0, clock)
    breaker.failure()

    assert breaker.allow() is True
    assert breaker.allow() is False
    breaker.abandon_probe()
    assert breaker.allow() is True
    assert breaker.allow() is False
