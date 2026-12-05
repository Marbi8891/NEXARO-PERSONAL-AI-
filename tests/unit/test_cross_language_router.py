"""Cross-language compatibility tests for the Python and Rust model routers."""

import json
from pathlib import Path
from typing import Any

from ai_gateway.router import classify_task, select_model

FIXTURE = Path(__file__).parents[2] / "contracts" / "fixtures" / "router-cases.json"


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_classification_matches_shared_rust_fixture() -> None:
    for case in _fixture()["classification_cases"]:
        assert classify_task(case["message"]) == case["task"], case["message"]


def test_model_selection_matches_shared_rust_fixture() -> None:
    for case in _fixture()["selection_cases"]:
        installed = [{"name": name} for name in case["installed"]]
        routing = select_model(
            case["message"],
            installed,
            case["overrides"],
            task=case["task_override"],
        )
        assert routing.task == case["expected_task"], case["message"]
        assert routing.model == case["expected_model"], case["message"]
        assert routing.fallback is case["fallback"], case["message"]
        assert routing.reason == case["expected_reason"], case["message"]
