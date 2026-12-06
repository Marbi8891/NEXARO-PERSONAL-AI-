#!/usr/bin/env python3
"""Reproducible benchmark of the Python router and the optional Rust (PyO3) router.

Measures, per workload and implementation:

- latency p50/p95/p99 per call (timed in batches: a single call can be shorter than the
  timer's own overhead, so each sample is a batch mean),
- single-thread throughput (calls per second),
- throughput with several threads (shows whether the GIL serialises the calls),
- peak transient Python memory of one call (tracemalloc; the Rust heap is not visible),
- for the advanced router, the JSON serialisation cost at the Python/Rust boundary,
- the boundary floor: a Rust call that does almost no work.

Only synthetic messages are used. Nothing is sent to a model, network or database.

Usage:
    PYTHONPATH=packages python scripts/bench_router.py [--iterations N] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
import tracemalloc
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from importlib import import_module
from typing import Any

from ai_gateway.router import classify_task, select_model

BATCH = 20
INSTALLED = [
    {"name": "qwen2.5:3b"},
    {"name": "qwen2.5-coder:3b"},
    {"name": "llama3.2:3b"},
    {"name": "gemma3:4b"},
]
NAMES = [item["name"] for item in INSTALLED]
_FILLER = "Necesito que revises el informe trimestral con el equipo y luego me digas qué opinas. "
WORKLOADS = {
    "short_30": "Corrige este script Python roto",
    "general_500": (_FILLER * 6)[:500],
    "long_4k": ("Analiza la arquitectura y compara opciones. " + _FILLER * 50)[:4000],
    "max_32k": (_FILLER * 400)[:32000],  # AI_MAX_INPUT_CHARS por defecto
}

Call = Callable[[], object]


def _native() -> Any | None:
    try:
        return import_module("nexaro_router_native")
    except ImportError:
        return None


def _budgeted(call: Call, iterations: int, budget_s: float) -> int:
    """Iterations that fit in about `budget_s` seconds (at least 5 batches)."""
    start = time.perf_counter()
    for _ in range(BATCH):
        call()
    per_call = (time.perf_counter() - start) / BATCH
    return max(5 * BATCH, min(iterations, int(budget_s / max(per_call, 1e-9))))


BUDGET_S = 1.5


def _latency(call: Call, iterations: int) -> dict[str, float]:
    iterations = _budgeted(call, iterations, BUDGET_S)
    for _ in range(max(10, iterations // 20)):  # calentamiento
        call()
    samples: list[float] = []
    for _ in range(max(1, iterations // BATCH)):
        start = time.perf_counter_ns()
        for _ in range(BATCH):
            call()
        samples.append((time.perf_counter_ns() - start) / BATCH / 1000)
    samples.sort()

    def pct(p: float) -> float:
        return samples[min(len(samples) - 1, int(p * len(samples)))]

    mean_us = statistics.fmean(samples)
    return {
        "p50_us": round(pct(0.50), 3),
        "p95_us": round(pct(0.95), 3),
        "p99_us": round(pct(0.99), 3),
        "samples": len(samples),
        "throughput_per_s": round(1_000_000 / mean_us),
    }


def _threaded_throughput(call: Call, iterations: int, threads: int) -> int:
    per_thread = max(1, _budgeted(call, iterations, BUDGET_S) // threads)

    def work() -> None:
        for _ in range(per_thread):
            call()

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=threads) as pool:
        for future in [pool.submit(work) for _ in range(threads)]:
            future.result()
    return round(per_thread * threads / (time.perf_counter() - start))


def _python_peak_bytes(call: Call) -> int:
    """Peak transient Python allocation of one call (max of 50). The Rust heap is not
    visible to tracemalloc: for the native call this is only the Python-side cost."""
    call()
    peaks = []
    tracemalloc.start()
    for _ in range(50):
        tracemalloc.reset_peak()
        before, _ = tracemalloc.get_traced_memory()
        call()
        _, peak = tracemalloc.get_traced_memory()
        peaks.append(peak - before)
    tracemalloc.stop()
    return max(peaks)


def _measure(call: Call, iterations: int, threads: int) -> dict[str, Any]:
    result: dict[str, Any] = _latency(call, iterations)
    result[f"throughput_{threads}_threads_per_s"] = _threaded_throughput(call, iterations, threads)
    result["python_peak_bytes"] = _python_peak_bytes(call)
    return result


def run(iterations: int, threads: int, workloads: list[str] | None = None) -> dict[str, Any]:
    selected = {name: WORKLOADS[name] for name in (workloads or WORKLOADS)}
    native = _native()
    report: dict[str, Any] = {
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "machine": platform.machine(),
            "native_extension": native is not None,
            "iterations": iterations,
            "batch": BATCH,
            "threads": threads,
        },
        "simple_router": {},
        "advanced_router_boundary": {},
    }
    for label, message in selected.items():
        row: dict[str, Any] = {
            "python": _measure(partial(select_model, message, INSTALLED), iterations, threads)
        }
        if native is not None:
            row["rust_pyo3"] = _measure(
                partial(native.select_model_native, message, NAMES, None, None),
                iterations,
                threads,
            )
        report["simple_router"][label] = row

    if native is not None:
        report["boundary_floor"] = {
            "python_classify_empty": _latency(lambda: classify_task(""), iterations),
            "rust_classify_empty": _latency(lambda: native.classify_task(""), iterations),
        }
        for label, message in selected.items():
            payload = {"message": message, "installed": NAMES, "model_metadata": INSTALLED}

            encoded = json.dumps(payload)

            def serialize(p: dict[str, Any] = payload) -> object:
                return json.loads(json.dumps(p))

            def total(p: dict[str, Any] = payload) -> object:
                return json.loads(native.route_advanced_json(json.dumps(p)))

            report["advanced_router_boundary"][label] = {
                "json_roundtrip_python": _latency(serialize, iterations),
                "rust_route_from_json_string": _latency(
                    partial(native.route_advanced_json, encoded), iterations
                ),
                "total_with_serialization": _latency(total, iterations),
            }
    return report


def _print_table(report: dict[str, Any]) -> None:
    env = report["environment"]
    print(f"Python {env['python']} · {env['platform']} · nativo={env['native_extension']}")
    print(
        f"{'carga':<12} {'impl.':<10} {'p50 µs':>9} {'p95 µs':>9} {'llamadas/s':>11} "
        f"{'hilos/s':>9} {'pico B':>9}"
    )
    for label, row in report["simple_router"].items():
        for impl, metrics in row.items():
            threads = metrics[f"throughput_{env['threads']}_threads_per_s"]
            print(
                f"{label:<12} {impl:<10} {metrics['p50_us']:>9} {metrics['p95_us']:>9} "
                f"{metrics['throughput_per_s']:>11} {threads:>9} "
                f"{metrics['python_peak_bytes']:>9}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--iterations", type=int, default=20_000)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--workloads", nargs="+", choices=sorted(WORKLOADS))
    parser.add_argument("--json", help="write the full report to this file")
    args = parser.parse_args(argv)
    report = run(args.iterations, args.threads, args.workloads)
    _print_table(report)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
