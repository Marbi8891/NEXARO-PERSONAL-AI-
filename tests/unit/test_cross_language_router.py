"""Contrato Python/Rust de NEXARO Router (ADR-0049). contracts/fixtures/router-cases.json se genera
con la referencia Python (scripts/router_fixtures.py); el crate Rust lo comprueba en `cargo test`
y aquí se comprueba que Python sigue produciendo exactamente lo mismo."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from ai_gateway.router import RULES, RULES_PATH

ROOT = Path(__file__).parents[2]
FIXTURE = ROOT / "contracts" / "fixtures" / "router-cases.json"


def test_fixture_matches_the_python_reference() -> None:
    result = subprocess.run(
        [sys.executable, "scripts/router_fixtures.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_fixture_covers_every_topic_and_decision_reason() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    topics = {case["task"] for case in data["classification_cases"]}
    assert topics == set(RULES["tasks"])
    reasons = {case["expected"]["reason_code"] for case in data["decision_cases"]}
    assert reasons >= {
        "user_preference",
        "configured",
        "specialist",
        "best_match",
        "kept",
        "switched",
        "ambiguous_kept",
        "no_candidate",
    }
    discards = {d[1] for case in data["decision_cases"] for d in case["expected"]["discarded"]}
    assert discards == {"unavailable", "reasoning_trace", "too_large", "context"}


def test_rust_reads_the_same_rules_file() -> None:
    source = (ROOT / "crates" / "nexaro-router" / "src" / "lib.rs").read_text(encoding="utf-8")
    assert "packages/ai_gateway/router_rules.json" in source
    assert RULES_PATH == ROOT / "packages" / "ai_gateway" / "router_rules.json"


@pytest.mark.parametrize("pattern_key", ["pattern"])
def test_rule_patterns_avoid_syntax_that_python_and_rust_read_differently(
    pattern_key: str,
) -> None:
    # Lookarounds y \b no existen igual en el crate regex; la frontera la pone cada lenguaje.
    for signals in RULES["signals"].values():
        for signal in signals:
            pattern = signal[pattern_key]
            assert "(?<" not in pattern and "(?=" not in pattern and "(?!" not in pattern
            assert "\\b" not in pattern and "\\w" not in pattern
