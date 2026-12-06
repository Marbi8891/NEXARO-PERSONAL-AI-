"""Benchmark reproducible del router por temática (ADR-0049): Python frente a Rust con los mismos
mensajes, los mismos cinco candidatos y el mismo modelo anterior. Mide µs por llamada de la
clasificación y de la decisión completa (sin red: el router es una función pura).

    cargo build --release -q -p nexaro-router --example bench
    python scripts/bench_router_topics.py --rounds 20
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "scripts"))

from ai_gateway.router import classify, declared_profile, route  # noqa: E402, I001
from router_fixtures import MESSAGES  # noqa: E402

BINARY = ROOT / "target" / "release" / "examples" / "bench"
CANDIDATES = [
    declared_profile(name, parameters_b=params)
    for name, params in (
        ("qwen2.5:3b", 3.1),
        ("qwen2.5-coder:3b", 3.1),
        ("llama3.2:3b", 3.2),
        ("gemma3:4b", 4.3),
        ("deepseek-r1:14b", 14.8),
    )
]


def corpus() -> list[str]:
    # Los mensajes del contrato más uno largo (un turno típico pega código o texto).
    long = "Corrige este script Python que lee un CSV con pandas y calcula la media. " * 40
    return [m for m in MESSAGES if m] + [long]


def python_times(messages: list[str], rounds: int) -> dict[str, float]:
    for message in messages:
        route(message, CANDIDATES, current="qwen2.5:3b")
    calls = len(messages) * rounds
    started = time.perf_counter()
    for _ in range(rounds):
        for message in messages:
            classify(message)
    classify_us = (time.perf_counter() - started) * 1e6 / calls
    started = time.perf_counter()
    for _ in range(rounds):
        for message in messages:
            route(message, CANDIDATES, current="qwen2.5:3b")
    route_us = (time.perf_counter() - started) * 1e6 / calls
    return {"classify_us": round(classify_us, 3), "route_us": round(route_us, 3)}


def rust_times(messages: list[str], rounds: int) -> dict[str, float]:
    run = subprocess.run(  # noqa: S603 - binario propio compilado en este repositorio
        [str(BINARY), str(rounds)],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True,
        text=True,
        check=True,
    )
    result: dict[str, float] = json.loads(run.stdout)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    messages = corpus()
    python = python_times(messages, args.rounds)
    rust = rust_times(messages, args.rounds)
    print(
        f"Equipo: {platform.processor() or platform.machine()} · Python {platform.python_version()}"
    )
    print(f"{len(messages)} mensajes x {args.rounds} rondas, 5 candidatos\n")
    print("| Medida | Python (µs/llamada) | Rust (µs/llamada) | Rust más rápido |")
    print("|---|---:|---:|---:|")
    for key, label in (("classify_us", "Clasificación"), ("route_us", "Decisión completa")):
        ratio = python[key] / rust[key] if rust[key] else float("inf")
        print(f"| {label} | {python[key]:.1f} | {rust[key]:.1f} | {ratio:.1f} veces |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
