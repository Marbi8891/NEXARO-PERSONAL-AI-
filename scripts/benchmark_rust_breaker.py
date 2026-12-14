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
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeAlias, cast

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
    if name == "timer_overhead":
        # Empty sequence: the cost of the timing loop itself, to read the others against.

        def operation() -> None:
            return None

        return operation, 0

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
        "timer_overhead": (1, 30.0),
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
                rss_after - rss_before if rss_before is not None and rss_after is not None else None
            ),
        }

    return results


CONTENDED_THRESHOLD = 4_294_967_295  # never opens, so every call takes the same path


def measure_contention(
    factory: Factory, *, iterations: int, threads: int
) -> dict[str, dict[str, float | int | None]]:
    """Shared breaker hammered by ``threads`` threads (GIL-bound for Python callers)."""

    def clock() -> float:
        return 100.0

    results: dict[str, dict[str, float | int | None]] = {}
    per_thread = max(1, iterations // threads)
    for name in ("contended_allow", "contended_failure"):
        breaker = factory(CONTENDED_THRESHOLD, 30.0, clock)
        barrier = threading.Barrier(threads + 1)
        chunks: list[list[int]] = []
        errors: list[BaseException] = []
        guard = threading.Lock()

        def worker(
            breaker: CircuitBreakerProtocol = breaker,
            name: str = name,
            barrier: threading.Barrier = barrier,
            chunks: list[list[int]] = chunks,
            errors: list[BaseException] = errors,
            guard: threading.Lock = guard,
        ) -> None:
            latencies = [0] * per_thread
            barrier.wait()
            try:
                for index in range(per_thread):
                    started = time.perf_counter_ns()
                    if name == "contended_allow":
                        if not breaker.allow():
                            raise AssertionError("closed breaker rejected traffic")
                    else:
                        breaker.failure()
                    latencies[index] = time.perf_counter_ns() - started
            except BaseException as error:  # surfaced in the main thread below
                with guard:
                    errors.append(error)
                return
            with guard:
                chunks.append(latencies)

        workers = [threading.Thread(target=worker) for _ in range(threads)]
        for thread in workers:
            thread.start()
        barrier.wait()
        wall_start = time.perf_counter()
        for thread in workers:
            thread.join()
        elapsed = time.perf_counter() - wall_start
        if errors:
            raise errors[0]
        if name == "contended_failure" and breaker.failures != per_thread * threads:
            raise AssertionError("concurrent failure updates were lost")

        latencies = [value for chunk in chunks for value in chunk]
        results[f"{name}_t{threads}"] = {
            "threads": threads,
            "samples": len(latencies),
            "operations_per_sample": 1,
            "p50_ns": percentile(latencies, 0.50),
            "p95_ns": percentile(latencies, 0.95),
            "p99_ns": percentile(latencies, 0.99),
            "mean_ns": round(statistics.fmean(latencies)),
            "operations_per_second": round(len(latencies) / elapsed, 2),
        }
    return results


def run_native_binary(
    binary: Path, *, iterations: int, warmup: int, threads: list[int]
) -> dict[str, Any]:
    """Run the pure-Rust example (no Python, no PyO3) with the same parameters."""
    command = [str(binary), "--iterations", str(iterations), "--warmup", str(warmup)]
    if threads:
        command += ["--threads", ",".join(map(str, threads))]
    completed = subprocess.run(command, check=True, capture_output=True, text=True)  # noqa: S603
    return cast(dict[str, Any], json.loads(completed.stdout))


SUMMARY_FIELDS = ("p50_ns", "p95_ns", "p99_ns", "mean_ns", "operations_per_second")


def summarize(runs: list[dict[str, object]]) -> dict[str, dict[str, dict[str, float]]]:
    """Median across repeats per implementation and scenario, plus p50 spread.

    A single run on a shared machine can move by tens of percent; compare medians and
    distrust any difference smaller than the reported spread.
    """
    grouped: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for run in runs:
        implementation = str(run["implementation"])
        for section in ("scenarios", "contention"):
            entries = cast(dict[str, dict[str, Any]], run.get(section) or {})
            for name, metrics in entries.items():
                grouped.setdefault(implementation, {}).setdefault(name, []).append(metrics)

    summary: dict[str, dict[str, dict[str, float]]] = {}
    for implementation, scenarios in grouped.items():
        for name, samples in scenarios.items():
            entry = {
                field: statistics.median(float(sample[field]) for sample in samples)
                for field in SUMMARY_FIELDS
            }
            p50s = [float(sample["p50_ns"]) for sample in samples]
            median_p50 = statistics.median(p50s)
            entry["p50_spread_pct"] = (
                round((max(p50s) - min(p50s)) / median_p50 * 100, 1) if median_p50 else 0.0
            )
            entry["repeats"] = len(samples)
            summary.setdefault(implementation, {})[name] = entry
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50_000)
    parser.add_argument("--warmup", type=int, default=5_000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--require-native",
        action="store_true",
        help="falla si la extensión PyO3 no está cargada (usar en CI)",
    )
    parser.add_argument(
        "--rust-native-bin",
        type=Path,
        help="binario de crates/nexaro-breaker/examples/breaker_bench para medir Rust sin PyO3",
    )
    parser.add_argument(
        "--threads",
        default="1,2,4",
        help="hilos para los escenarios de contención, separados por comas ('' los omite)",
    )
    args = parser.parse_args()

    if args.iterations < 1 or args.warmup < 0 or args.repeats < 1:
        parser.error("--iterations y --repeats deben ser > 0; --warmup debe ser >= 0")
    try:
        thread_counts = [int(item) for item in args.threads.split(",") if item.strip()]
    except ValueError:
        parser.error("--threads debe ser una lista de enteros separados por comas")
    if any(count < 1 for count in thread_counts):
        parser.error("--threads debe contener enteros > 0")
    if args.rust_native_bin is not None and not args.rust_native_bin.is_file():
        parser.error(f"--rust-native-bin no existe: {args.rust_native_bin}")

    def python_factory(threshold: int, cooldown: float, clock: Clock) -> CircuitBreakerProtocol:
        return CircuitBreaker(threshold, cooldown, clock)

    implementations: dict[str, Factory] = {"python": python_factory}

    try:
        from importlib import import_module

        native_module = import_module("nexaro_breaker")
        native_type = native_module.__dict__["RustCircuitBreaker"]
    except (ImportError, OSError, AttributeError) as exc:
        native_status = f"unavailable: {type(exc).__name__}"
        if args.require_native:
            print(f"error: extensión nativa no cargada ({native_status})", file=sys.stderr)
            return 2
        print(
            f"aviso: extensión nativa no cargada ({native_status}); solo se mide Python",
            file=sys.stderr,
        )
    else:
        from ai_gateway.rust_breaker import optional_rust_breaker_factory

        native_probe = optional_rust_breaker_factory(1, 0.0, lambda: 100.0)
        if not isinstance(native_probe, native_type):
            raise RuntimeError("La fábrica opcional no seleccionó la extensión nativa")
        implementations["rust"] = optional_rust_breaker_factory
        native_status = "loaded"

    runs: list[dict[str, object]] = []
    names = list(implementations)
    if args.rust_native_bin is not None:
        names.append("rust_native")
    for repeat in range(args.repeats):
        order = names if repeat % 2 == 0 else list(reversed(names))
        for implementation in order:
            if implementation == "rust_native":
                native = run_native_binary(
                    args.rust_native_bin,
                    iterations=args.iterations,
                    warmup=args.warmup,
                    threads=thread_counts,
                )
                runs.append({"repeat": repeat + 1, "implementation": implementation, **native})
                continue
            factory = implementations[implementation]
            contention: dict[str, dict[str, float | int | None]] = {}
            for threads in thread_counts:
                contention.update(
                    measure_contention(factory, iterations=args.iterations, threads=threads)
                )
            runs.append(
                {
                    "repeat": repeat + 1,
                    "implementation": implementation,
                    "scenarios": measure(
                        factory,
                        iterations=args.iterations,
                        warmup=args.warmup,
                    ),
                    "contention": contention,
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
            "contention_threads": thread_counts,
            "rust_native": "measured" if args.rust_native_bin is not None else "not requested",
            "rss_measurement": "psutil" if psutil is not None else "unavailable",
        },
        "native_extension": native_status,
        "summary": summarize(runs),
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
