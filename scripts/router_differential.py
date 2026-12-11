#!/usr/bin/env python3
"""Compare the advanced Rust router with the Python reference from PR #79.

The reference implementation is executed in a separate process with its own
PYTHONPATH so the two ai_gateway.router modules cannot shadow each other.
Only synthetic fixture messages are sent to either implementation.
"""


from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

REFERENCE_PROGRAM = r"""
import json
import sys
from ai_gateway.router import select_model

cases = json.load(sys.stdin)
results = []
for data in cases:
    routing = select_model(
        data["message"],
        data["installed"],
        data.get("overrides"),
        task=data.get("task_override"),
        model_metadata=data.get("model_metadata"),
    )
    results.append({
        "task": routing.task,
        "complexity": routing.complexity,
        "model": routing.model,
        "fallback": routing.fallback,
        "reason": routing.reason,
        "candidates": list(routing.candidates),
    })
json.dump(results, sys.stdout, ensure_ascii=False)
"""


# Vocabulary for seeded random cases: keywords, accents in NFC and NFD, joiners, control
# separators and model names with tag and case variants. Every value is synthetic.
_WORDS = (
    "hola",
    "código",
    "CÓDIGO",
    "co\u0301digo",
    "Python",
    "script",
    "api",
    "api\u0301",
    "api\u200d",
    "git\u0301",
    "el_api",
    "redacta",
    "email",
    "draft\u0300",
    "analiza",
    "arquitectura",
    "AUDITORÍA",
    "diseña",
    "compare",
    "y",
    "y\u0301",
    "and",
    "luego",
    "además",
    "```",
    "producción",
    "refactor",
    "trade-offs",
    "\u001c",
    "\u00a0",
    "\u2028",
    "\u0085",
    "\u017fcript",  # long s: folds to "s" under IGNORECASE
    "\u212aode",
    "İ",
    "²",
    "naïve",
    "plan de implementación",
)
_FAMILIES = (
    "qwen2.5-coder",
    "deepseek-coder",
    "codellama",
    "qwen2.5",
    "gemma3",
    "llama3.2",
    "QWEN2.5",
    "Gemma3",
    "mistral",
    "embed",
    "",
)
_TAGS = ("", ":latest", ":LATEST", ":3b", ":7B")
_TASKS = ("coding", "writing", "reasoning", "general")


def random_cases(count: int, seed: int) -> list[dict[str, Any]]:
    """Seeded inputs that explore names, overrides, metadata and text edge cases."""
    rng = random.Random(seed)  # noqa: S311 - reproducible test data, not security

    def name() -> str:
        return rng.choice(_FAMILIES) + rng.choice(_TAGS)

    cases = []
    for index in range(count):
        size = rng.choice((0, 1, 3, 8, 40, 130, 400))
        message = rng.choice((" ", "\n", "\t")).join(rng.choice(_WORDS) for _ in range(size))
        installed = [{"name": name()} for _ in range(rng.randint(0, 6))]
        metadata = []
        for item in installed:
            entry: dict[str, Any] = {"name": item["name"]}
            if rng.random() < 0.3:
                entry["capabilities"] = rng.choice((["completion"], ["embedding"], []))
            if rng.random() < 0.3:
                entry["context_length"] = rng.choice((1024, 2048, 131072, True, -1, None, "8192"))
            if rng.random() < 0.3:
                entry["loaded"] = rng.choice((True, False, 1, "true"))
            metadata.append(entry)
        overrides = {task: name() for task in _TASKS if rng.random() < 0.3}
        if rng.random() < 0.15:
            overrides[rng.choice(_TASKS)] = ""
        data: dict[str, Any] = {
            "message": message,
            "installed": installed,
            "overrides": overrides,
            "task_override": rng.choice((None, None, *_TASKS)),
        }
        if rng.random() < 0.7:
            data["model_metadata"] = metadata
        cases.append({"name": f"random_{seed}_{index}", "input": data})
    return cases


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--python-reference", required=True, type=Path)
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("contracts/fixtures/router-differential-cases.json"),
    )
    parser.add_argument("--random", type=int, default=0, help="extra seeded random cases")
    parser.add_argument("--seed", type=int, default=20261206)
    args = parser.parse_args()

    reference = args.python_reference.resolve()
    cases_path = args.cases.resolve()
    cases = json.loads(cases_path.read_text(encoding="utf-8"))["cases"]
    cases += random_cases(args.random, args.seed)
    inputs = [case["input"] for case in cases]

    env = os.environ.copy()
    reference_paths = [
        str(reference / "packages"),
        str(reference / "apps" / "api"),
    ]
    env["PYTHONPATH"] = os.pathsep.join(reference_paths)
    # Safe here: the executable and inline program are fixed constants; fixture data
    # is passed over stdin, never interpolated into a command or shell invocation.
    python = subprocess.run(  # noqa: S603
        [sys.executable, "-c", REFERENCE_PROGRAM],
        input=json.dumps(inputs, ensure_ascii=False),
        text=True,
        capture_output=True,
        cwd=reference,
        env=env,
        check=False,
    )
    if python.returncode:
        print("Python reference execution failed:", file=sys.stderr)
        print(python.stderr, file=sys.stderr)
        return python.returncode

    try:
        import nexaro_router_native
    except ImportError as exc:
        print(f"Rust PyO3 extension unavailable: {exc}", file=sys.stderr)
        return 2

    expected: list[dict[str, Any]] = json.loads(python.stdout)
    mismatches = []
    for case, python_result in zip(cases, expected, strict=True):
        rust_result = json.loads(
            nexaro_router_native.route_advanced_json(json.dumps(case["input"], ensure_ascii=False))
        )
        if rust_result != python_result:
            mismatches.append(
                {
                    "name": case["name"],
                    "python": python_result,
                    "rust": rust_result,
                }
            )

    if mismatches:
        print(json.dumps(mismatches[:10], ensure_ascii=False, indent=2), file=sys.stderr)
        print(
            f"FAILED: {len(mismatches)}/{len(cases)} differential cases differ",
            file=sys.stderr,
        )
        return 1

    print(f"PASS: {len(cases)} advanced Python/Rust differential cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
