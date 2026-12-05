"""Cross-language compatibility tests for the Python and Rust circuit breakers."""

import json
from pathlib import Path
from typing import Any

from ai_gateway.breaker import CircuitBreaker

FIXTURE = Path(__file__).parents[2] / "contracts" / "fixtures" / "breaker-cases.json"


class Clock:
    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_state_transitions_match_shared_rust_fixture() -> None:
    for case in _fixture()["cases"]:
        clock = Clock(case["initial_time"])
        breaker = CircuitBreaker(case["threshold"], case["cooldown_seconds"], clock)

        for index, action in enumerate(case["actions"]):
            op = action["op"]
            if op == "advance":
                clock.now += action["seconds"]
                actual = None
            elif op == "allow":
                actual = breaker.allow()
            elif op == "failure":
                breaker.failure()
                actual = None
            elif op == "success":
                breaker.success()
                actual = None
            elif op == "abandon":
                breaker.abandon_probe()
                actual = None
            elif op == "state":
                actual = breaker.state
            else:
                raise AssertionError(f"Unknown fixture action: {op}")

            if "expected" in action:
                assert actual == action["expected"], f"{case['name']} action {index}"
