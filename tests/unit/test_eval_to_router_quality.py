"""Evaluación → calidad del router (ADR-TRAIN-001, incremento 2): mapeo completo, recuento por
temática, umbral de muestra y salida que el router carga sin cambios."""

import importlib.util
import json
from pathlib import Path

import pytest

from ai_gateway.model_catalog import load_quality
from ai_gateway.router import ROUTER_TASKS
from products.personal_ai.prompts import AGENT_RULES

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rq = _load("eval_to_router_quality", "scripts/eval_to_router_quality.py")
qe = _load("quality_eval_for_router", "scripts/quality_eval.py")

CASES = {c["id"]: c for c in qe.load_cases(qe.DEFAULT_CASES)}


def _result(model: str, case_id: str, ok: bool, error: str | None = None) -> dict:
    return {
        "model": model,
        "case_id": case_id,
        "error": error,
        "checks": [] if error else [{"name": "incluye", "passed": ok, "detail": ""}],
    }


def test_every_category_and_agent_maps_to_a_router_task() -> None:
    assert set(rq.CATEGORY_TASK) == qe.CATEGORIES
    assert set(rq.MODE_TASK) == set(AGENT_RULES) - {"general"}
    assert set(rq.CATEGORY_TASK.values()) | set(rq.MODE_TASK.values()) <= set(ROUTER_TASKS)


def test_every_real_case_gets_a_task() -> None:
    tasks = {case_id: rq.task_of(case) for case_id, case in CASES.items()}
    assert set(tasks.values()) <= set(ROUTER_TASKS)
    # El agente del caso manda sobre su categoría.
    assert tasks["agente-security-wifi-ajena"] == "cybersecurity"
    assert tasks["agente-data-media"] == "data"
    # SYSTEM ADMINISTRATION (redes) va a coding.
    assert tasks["redes-subred"] == "coding"


def test_tally_counts_passes_per_model_and_task_with_canonical_names() -> None:
    results = [
        _result("qwen2.5:3b", "py-iban", True),
        _result("qwen2.5:3b", "py-nif", False),
        _result("qwen2.5:3b", "seg-owasp", True),
        _result("llama3.2", "py-iban", True),  # sin etiqueta → llama3.2:latest
        _result("qwen2.5:3b", "py-bug", False, error="timeout"),  # error = suspenso
    ]
    counts = rq.tally(results, CASES)
    assert counts["qwen2.5:3b"]["coding"] == [1, 3]
    assert counts["qwen2.5:3b"]["cybersecurity"] == [1, 1]
    assert counts["llama3.2:latest"]["coding"] == [1, 1]


def test_pairs_below_min_cases_are_left_out() -> None:
    counts = {"m:1": {"coding": [4, 5], "data": [2, 2]}}
    assert rq.quality(counts, 5) == {"m:1": {"coding": 0.8}}
    assert rq.quality(counts, 6) == {}


def test_ungraded_results_are_rejected() -> None:
    with pytest.raises(ValueError, match="no está puntuado"):
        rq.tally([{"model": "m:1", "case_id": "py-iban", "error": None}], CASES)
    with pytest.raises(ValueError, match="no está puntuado"):
        rq.tally([{"model": "m:1", "case_id": "py-iban", "error": None, "checks": []}], CASES)


def test_unknown_case_is_rejected() -> None:
    with pytest.raises(ValueError, match="caso desconocido"):
        rq.tally([_result("m:1", "no-existe", True)], CASES)


def test_output_file_loads_in_the_router(tmp_path: Path) -> None:
    graded = tmp_path / "puntuadas.json"
    coding_ids = [i for i, c in CASES.items() if rq.task_of(c) == "coding"][:6]
    results = [_result("qwen2.5:1.5b", i, n % 2 == 0) for n, i in enumerate(coding_ids)]
    graded.write_text(json.dumps(results), encoding="utf-8")
    out = tmp_path / "router_quality.json"

    assert rq.main([str(graded), "--out", str(out)]) == 0
    assert load_quality(out) == {"qwen2.5:1.5b": {"coding": 0.5}}


def test_nothing_reaches_the_threshold_returns_1(tmp_path: Path) -> None:
    graded = tmp_path / "puntuadas.json"
    graded.write_text(json.dumps([_result("m:1", "py-iban", True)]), encoding="utf-8")
    assert rq.main([str(graded)]) == 1
