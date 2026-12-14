"""Reproducible microbenchmarks for the Python and optional Rust circuit breakers.

Run from the repository root with:
    PYTHONPATH=packages python scripts/benchmark_rust_breaker.py
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeAlias

try:
    import psutil
except ImportError:  # Optional: the benchmark remains usable without psutil.
    psutil = None  # type: ignore[assignment]

from ai_gateway.breaker import CircuitBreaker, CircuitBreakerProtocol

Clock: TypeAlias = Callable[[], float]
Factory: TypeAlias = Callable[[int, float, Clock], CircuitBreakerProtocol]


def percentile(values: list[int], fraction: float) -> int:
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def scenario(name: str, breaker: CircuitBreakerProtocol) -> tuple[Callable[[], None], int]:
    if name == "closed_allow":

        def operation() -> None:
            if not breaker.allow():
                raise AssertionError("closed breaker rejected traffic")

        return operation, 1

    if name == "failure_success":

        def operation() -> None:
            breaker.failure()
            breaker.success()
            if breaker.failures != 0:
                raise AssertionError("success did not reset the failure count")

        return operation, 2

    if name == "open_reject":

        def operation() -> None:
            breaker.failure()
            if breaker.allow():
                raise AssertionError("open breaker admitted traffic before cooldown")
            breaker.success()

        return operation, 3

    if name == "half_open_probe":

        def operation() -> None:
            breaker.failure()
            if not breaker.allow():
                raise AssertionError("half-open breaker rejected its probe")
            if breaker.allow():
                raise AssertionError("half-open breaker admitted more than one probe")
            breaker.success()

        return operation, 4

    raise ValueError(f"Unknown benchmark scenario: {name}")


def measure(
    factory: Factory,
    *,
    iterations: int,
    warmup: int,
) -> dict[str, dict[str, float | int | None]]:
    def clock() -> float:
        return 100.0

    process = psutil.Process() if psutil is not None else None
    results: dict[str, dict[str, float | int | None]] = {}

    configurations = {
        "closed_allow": (1, 30.0),
        "failure_success": (1, 30.0),
        "open_reject": (1, 30.0),
        "half_open_probe": (1, 0.0),
    }

    for name, (threshold, cooldown) in configurations.items():
        breaker = factory(threshold, cooldown, clock)
        operation, operations_per_sample = scenario(name, breaker)

        for _ in range(warmup):
            operation()

        latencies = [0] * iterations
        rss_before = process.memory_info().rss if process is not None else None
        cpu_start = time.process_time()
        wall_start = time.perf_counter()

        for index in range(iterations):
            started = time.perf_counter_ns()
            operation()
            latencies[index] = time.perf_counter_ns() - started

        elapsed = time.perf_counter() - wall_start
        cpu_elapsed = time.process_time() - cpu_start
        rss_after = process.memory_info().rss if process is not None else None
        total_operations = iterations * operations_per_sample

        results[name] = {
            "samples": iterations,
            "operations_per_sample": operations_per_sample,
            "p50_ns": percentile(latencies, 0.50),
            "p95_ns": percentile(latencies, 0.95),
            "p99_ns": percentile(latencies, 0.99),
            "mean_ns": round(statistics.fmean(latencies)),
            "samples_per_second": round(iterations / elapsed, 2),
            "operations_per_second": round(total_operations / elapsed, 2),
            "cpu_seconds": round(cpu_elapsed, 6),
            "rss_delta_bytes": (
                rss_after - rss_before
                if rss_before is not None and rss_after is not None
                else None
            ),
        }

    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50_000)
    parser.add_argument("--warmup", type=int, default=5_000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.iterations < 1 or args.warmup < 0 or args.repeats < 1:
        parser.error("--iterations y --repeats deben ser > 0; --warmup debe ser >= 0")

    def python_factory(threshold: int, cooldown: float, clock: Clock) -> CircuitBreakerProtocol:
        return CircuitBreaker(threshold, cooldown, clock)

    implementations: dict[str, Factory] = {"python": python_factory}

    try:
        from importlib import import_module

        native_module = import_module("nexaro_breaker")
        native_type = native_module.__dict__["RustCircuitBreaker"]
    except (ImportError, OSError, AttributeError) as exc:
        native_status = f"unavailable: {type(exc).__name__}"
    else:
        from ai_gateway.rust_breaker import optional_rust_breaker_factory

        native_probe = optional_rust_breaker_factory(1, 0.0, lambda: 100.0)
        if not isinstance(native_probe, native_type):
            raise RuntimeError("La fábrica opcional no seleccionó la extensión nativa")
        implementations["rust"] = optional_rust_breaker_factory
        native_status = "loaded"

    runs: list[dict[str, object]] = []
    names = list(implementations)
    for repeat in range(args.repeats):
        order = names if repeat % 2 == 0 else list(reversed(names))
        for implementation in order:
            runs.append(
                {
                    "repeat": repeat + 1,
                    "implementation": implementation,
                    "scenarios": measure(
                        implementations[implementation],
                        iterations=args.iterations,
                        warmup=args.warmup,
                    ),
                }
            )

    report: dict[str, object] = {
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "processor": platform.processor() or "unknown",
            "logical_cpus": (
                psutil.cpu_count(logical=True) if psutil is not None else os.cpu_count()
            ),
            "iterations": args.iterations,
            "warmup": args.warmup,
            "repeats": args.repeats,
            "clock": "constant monotonic test clock (100.0)",
            "concurrency": 1,
            "rss_measurement": "psutil" if psutil is not None else "unavailable",
        },
        "native_extension": native_status,
        "runs": runs,
    }

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
