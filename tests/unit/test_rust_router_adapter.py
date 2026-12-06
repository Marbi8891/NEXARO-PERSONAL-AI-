import importlib
import json
import os
import sys
import types
from pathlib import Path

import pytest

from ai_gateway.router import select_model
from ai_gateway.rust_router import (
    classify_task_with_optional_rust,
    select_model_with_optional_rust,
)

FIXTURE = Path(__file__).parents[2] / "contracts" / "fixtures" / "router-cases.json"


def _native_or_skip():
    """Skip without the extension, except in the native workflow, where it must be present."""
    if os.environ.get("NEXARO_REQUIRE_NATIVE_ROUTER") == "1":
        return importlib.import_module("nexaro_router_native")
    return pytest.importorskip(
        "nexaro_router_native", reason="Native extension is built in the dedicated Rust workflow"
    )


def _fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_python_remains_default_even_if_native_module_is_present(monkeypatch):
    native = types.SimpleNamespace(
        classify_task=lambda message: (_ for _ in ()).throw(AssertionError("Rust called"))
    )
    monkeypatch.setitem(sys.modules, "nexaro_router_native", native)

    assert classify_task_with_optional_rust("hola") == "general"
    result = select_model_with_optional_rust("hola", [{"name": "qwen2.5:3b"}])
    assert result.model == "qwen2.5:3b"


def test_optional_adapter_falls_back_when_extension_is_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "nexaro_router_native", None)

    assert classify_task_with_optional_rust("Analiza la arquitectura", use_rust=True) == "reasoning"
    result = select_model_with_optional_rust(
        "Corrige este script Python",
        [{"name": "qwen2.5-coder:3b"}],
        use_rust=True,
    )
    assert result.model == "qwen2.5-coder:3b"


def test_optional_adapter_calls_native_implementation(monkeypatch):
    class Native:
        @staticmethod
        def classify_task(message):
            return "coding"

        @staticmethod
        def select_model_native(message, installed, overrides=None, task=None):
            return ("coding", "qwen2.5-coder:3b", "native selection", False)

    monkeypatch.setitem(sys.modules, "nexaro_router_native", Native)

    assert classify_task_with_optional_rust("anything", use_rust=True) == "coding"
    result = select_model_with_optional_rust(
        "anything",
        [{"name": "qwen2.5-coder:3b"}],
        use_rust=True,
    )
    assert (result.task, result.model, result.reason, result.fallback) == (
        "coding",
        "qwen2.5-coder:3b",
        "native selection",
        False,
    )


def test_native_adapter_matches_shared_cross_language_fixtures():
    native = _native_or_skip()

    for case in _fixture()["classification_cases"]:
        assert native.classify_task(case["message"]) == case["task"]

    for case in _fixture()["selection_cases"]:
        result = native.select_model_native(
            case["message"],
            case["installed"],
            case["overrides"],
            case["task_override"],
        )
        task, model, reason, fallback = result
        assert task == case["expected_task"]
        assert model == case["expected_model"]
        assert reason == case["expected_reason"]
        assert fallback is case["fallback"]


def test_python_and_native_results_match_for_shared_fixtures():
    _native_or_skip()

    for case in _fixture()["selection_cases"]:
        installed = [{"name": name} for name in case["installed"]]
        python_result = select_model(
            case["message"],
            installed,
            case["overrides"],
            task=case["task_override"],
        )
        native_result = select_model_with_optional_rust(
            case["message"],
            installed,
            case["overrides"],
            task=case["task_override"],
            use_rust=True,
        )
        assert native_result == python_result


def test_advanced_native_router_matches_golden_contract_cases():
    native = _native_or_skip()

    for case in _fixture()["advanced_native_cases"]:
        result = json.loads(native.route_advanced_json(json.dumps(case["input"])))
        assert result == case["expected"], case["name"]
