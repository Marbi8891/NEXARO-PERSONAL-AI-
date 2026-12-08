"""Run the same Circuit Breaker scenarios consumed by the Rust crate."""

import json
from pathlib import Path
from typing import Any

from ai_gateway.breaker import CircuitBreaker


def _load_shared_cases() -> list[dict[str, Any]]:
    fixture_path = (
        Path(__file__).resolve().parents[2]
        / "contracts"
        / "fixtures"
        / "breaker-cases.json"
    )
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    return payload["cases"]


def test_python_breaker_matches_shared_rust_fixture() -> None:
    for case in _load_shared_cases():
        now = float(case["initial_time"])
        clock = lambda: now
        breaker = CircuitBreaker(
            int(case["threshold"]),
            float(case["cooldown_seconds"]),
            clock,
        )

        for index, action in enumerate(case["actions"]):
            operation = action["op"]
            actual: object | None = None

            if operation == "advance":
                now += float(action["seconds"])
            elif operation == "allow":
                actual = breaker.allow()
            elif operation == "failure":
                breaker.failure()
            elif operation == "success":
                breaker.success()
            elif operation == "abandon":
                breaker.abandon_probe()
            elif operation == "state":
                actual = breaker.state
            else:
                raise AssertionError(f"Unknown fixture operation: {operation}")

            if "expected" in action:
                assert actual == action["expected"], (
                    f"{case['name']} action {index} ({operation})"
                )
