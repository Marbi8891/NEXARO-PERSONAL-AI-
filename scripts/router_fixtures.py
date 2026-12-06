"""Genera contracts/fixtures/router-cases.json con la implementación de referencia (Python) de
NEXARO Router (ADR-0049). El crate Rust `nexaro-router` y tests/unit/test_cross_language_router.py
comprueban contra este archivo que ambos lenguajes clasifican y deciden igual.

    python scripts/router_fixtures.py          # reescribe el fixture
    python scripts/router_fixtures.py --check  # falla si el fixture no coincide con Python
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ai_gateway.router import Weights, classify, declared_profile, route  # noqa: E402

FIXTURE = ROOT / "contracts" / "fixtures" / "router-cases.json"

MESSAGES = [
    "Escanea mi red con nmap y explica los puertos abiertos",
    "¿Cómo funciona un ataque XSS y cómo lo mitigo según OWASP?",
    "Explain the XSS vulnerability in this Python code",
    "Ayúdame a depurar este código Python",
    "```\nprint(1)\n```",
    "Usa inyección de dependencias en FastAPI",
    "PROGRAMACIÓN en Python",
    "python script Python SCRIPT",
    "Redacta un script en Python que lea un CSV",
    "Analiza este CSV de ventas con pandas",
    "¿Qué es un índice en SQL y cuándo conviene crearlo?",
    "Deriva la función f(x)=x^2+3x",
    "Demuestra el teorema de Pitágoras",
    "Investiga el estado del arte en RAG",
    "Busca bibliografía sobre aprendizaje federado",
    "Redacta un correo formal para pedir una entrevista",
    "CORREO a mi jefe",
    "Resume este texto en tres frases",
    "Escribe un email a mi jefe sobre el bug de producción",
    "Analiza la arquitectura y compara las alternativas",
    "Planifica paso a paso la migración",
    "Implementa una política de copias de seguridad para mi empresa",
    "Calcula el IVA de 1200 euros",
    "y si fuera con una tupla?",
    "Explícame en un párrafo qué es la inflación",
    "¿Qué tal estás hoy?",
    "",
    "Ǆython código",  # mayúsculas fuera de ASCII
    "código_python no es una palabra de la lista",
    "sql-injection y SQL injection",
    "éxcel y excel",  # marca combinante: no es letra para \w
    "C++ y C# no son señales; Kotlin sí",
]

FULL = [
    {"name": "qwen2.5:3b", "parameters_b": 3.1},
    {"name": "qwen2.5-coder:3b", "parameters_b": 3.1},
    {"name": "llama3.2:3b", "parameters_b": 3.2},
    {"name": "gemma3:4b", "parameters_b": 4.3},
    {"name": "deepseek-r1:14b", "parameters_b": 14.8},
]
MEASURED = [
    {"name": "qwen2.5:3b", "parameters_b": 3.1, "loaded": True, "tokens_per_second": 7.1},
    {"name": "qwen2.5-coder:3b", "parameters_b": 3.1, "loaded": False, "tokens_per_second": 7.3},
    {"name": "llama3.2:latest", "parameters_b": 3.2, "loaded": False, "tokens_per_second": 8.0},
    {"name": "gemma3:4b", "parameters_b": 4.3, "loaded": False, "context_window": 131072},
]

DECISIONS: list[dict[str, Any]] = [
    {"message": "Corrige este script Python", "candidates": FULL},
    {"message": "Corrige este script Python", "candidates": FULL, "current": "qwen2.5:3b"},
    {"message": "¿Qué tal estás?", "candidates": FULL, "current": "qwen2.5-coder:3b"},
    {"message": "Redacta un correo formal", "candidates": FULL, "current": "qwen2.5:3b"},
    {"message": "y si fuera con una tupla?", "candidates": FULL, "current": "qwen2.5-coder:3b"},
    {
        "message": "Explícame en un párrafo qué es la inflación",
        "candidates": FULL,
        "current": "qwen2.5-coder:3b",
    },
    {"message": "Explain the XSS vulnerability in this Python code", "candidates": FULL},
    {"message": "Analiza este CSV de ventas con pandas", "candidates": MEASURED},
    {"message": "Redacta un correo", "candidates": MEASURED, "current": "llama3.2"},
    {"message": "Razona paso a paso este acertijo", "candidates": FULL},
    {
        "message": "Razona paso a paso este acertijo",
        "candidates": FULL,
        "preferences": {"reasoning": "deepseek-r1:14b"},
    },
    {
        "message": "Corrige este script",
        "candidates": FULL,
        "preferences": {"coding": "codellama:7b"},
        "overrides": {"coding": "llama3.2:3b"},
    },
    {
        "message": "Corrige este script Python",
        "candidates": [{"name": "codellama:7b"}, {"name": "qwen2.5:3b"}],
        "needed_context": 20000,
    },
    {
        "message": "Corrige este script Python",
        "candidates": [
            {"name": "qwen2.5-coder:3b", "available": False},
            {"name": "qwen2.5:3b"},
            {"name": "mistral:7b", "parameters_b": 7.2},
        ],
    },
    {
        "message": "Redacta un correo formal",
        "candidates": [
            {"name": "qwen2.5:3b"},
            {"name": "llama3.2:3b", "quality": {"writing": 0.9}},
            {"name": "gpt-x", "cost_per_1k_tokens": 0.002},
        ],
    },
    {"message": "hola", "candidates": [{"name": "mistral-large:123b", "parameters_b": 123.0}]},
    {"message": "Analiza esto", "candidates": []},
    {"message": "Corrige este script", "candidates": FULL, "max_fallbacks": 0},
    {
        "message": "Redacta un correo",
        "candidates": FULL,
        "current": "qwen2.5:3b",
        "weights": "switch=0,latency=0",
    },
    {"message": "Lo que sea", "candidates": FULL, "task": "writing"},
    {"message": "Calcula el IVA de 1200 euros", "candidates": FULL, "threshold": 0.3},
]


def classification_case(message: str) -> dict[str, Any]:
    result = classify(message)
    return {
        "message": message,
        "task": result.task,
        "confidence": result.confidence,
        "scores": dict(sorted(result.scores.items())),
        "secondary": result.secondary,
        "ambiguous": result.ambiguous,
        "guess": result.guess,
    }


def decision_case(case: dict[str, Any]) -> dict[str, Any]:
    profiles = [
        declared_profile(c["name"], **{k: v for k, v in c.items() if k != "name"})
        for c in case["candidates"]
    ]
    weights = Weights.parse(case["weights"]) if case.get("weights") else None
    decision = route(
        case["message"],
        profiles,
        task=case.get("task"),
        current=case.get("current"),
        preferences=case.get("preferences"),
        overrides=case.get("overrides"),
        weights=weights,
        threshold=case.get("threshold"),
        needed_context=case.get("needed_context"),
        max_fallbacks=case.get("max_fallbacks"),
    )
    return {
        **{"task": None, "current": None, "preferences": {}, "overrides": {}},
        **{"weights": None, "threshold": None, "needed_context": None, "max_fallbacks": None},
        **case,
        "expected": {
            "task": decision.task,
            "model": decision.model,
            "reason_code": decision.reason_code,
            "reason": decision.reason,
            "fallbacks": list(decision.fallbacks),
            "discarded": [[d.model, d.reason] for d in decision.discarded],
            "ranking": [[s.model, s.score] for s in decision.ranking],
        },
    }


def build() -> dict[str, Any]:
    return {
        "_comment": "Generado por scripts/router_fixtures.py (referencia Python). No editar.",
        "classification_cases": [classification_case(m) for m in MESSAGES],
        "decision_cases": [decision_case(c) for c in DECISIONS],
    }


def render() -> str:
    return json.dumps(build(), ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str]) -> int:
    text = render()
    if "--check" in argv:
        if FIXTURE.read_text(encoding="utf-8") != text:
            print("router-cases.json no coincide con Python: ejecuta scripts/router_fixtures.py")
            return 1
        return 0
    FIXTURE.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
