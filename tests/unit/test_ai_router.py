"""NEXARO Router: clasificación local, complejidad y selección de modelos instalados."""

import pytest

from ai_gateway.router import (
    analyze_complexity,
    classify_task,
    select_model,
    temperature_for_task,
)

INSTALLED = [
    {"name": "qwen2.5:3b"},
    {"name": "qwen2.5-coder:3b"},
    {"name": "llama3.2:latest"},
    {"name": "gemma3:4b"},
]


@pytest.mark.parametrize(
    ("message", "task"),
    [
        ("Ayúdame a depurar este código Python", "coding"),
        (chr(96) * 3 + "print(1)" + chr(96) * 3, "coding"),
        ("Redacta un correo formal para pedir una entrevista", "writing"),
        ("Resume este texto en tres frases", "writing"),
        ("Analiza la arquitectura y compara las alternativas", "reasoning"),
        ("¿Qué tal estás hoy?", "general"),
    ],
)
def test_classifies_spanish_and_english_requests(message: str, task: str) -> None:
    assert classify_task(message) == task


def test_code_wins_over_writing_when_both_appear() -> None:
    assert classify_task("Redacta un script en Python que lea un CSV") == "coding"


def test_complexity_is_low_for_simple_requests() -> None:
    assert analyze_complexity("¿Qué es una variable?") == "low"


def test_complexity_increases_for_architecture_and_long_requests() -> None:
    message = "Diseña la arquitectura completa y compara alternativas. " + (
        "Explica los riesgos y los pasos de implementación. " * 45
    )
    assert analyze_complexity(message) in {"high", "very_high"}


def test_picks_preferred_installed_family_and_exposes_candidates() -> None:
    routing = select_model("Corrige este script Python", INSTALLED)
    assert (routing.task, routing.model, routing.fallback) == (
        "coding",
        "qwen2.5-coder:3b",
        False,
    )
    assert routing.candidates[0] == routing.model
    installed_names = {model["name"] for model in INSTALLED}
    assert all(candidate in installed_names for candidate in routing.candidates)


def test_without_preferred_model_it_falls_back_to_configured_one() -> None:
    routing = select_model("Corrige este script Python", [{"name": "mistral:7b"}])
    assert routing.model is None and routing.fallback
    assert routing.to_dict("mistral:7b")["model"] == "mistral:7b"


def test_override_is_used_only_if_installed() -> None:
    assert select_model("hola", INSTALLED, {"general": "gemma3:4b"}).model == "gemma3:4b"
    assert select_model("hola", INSTALLED, {"general": "mistral:7b"}).model == "qwen2.5:3b"


def test_no_installed_models_means_configured_model() -> None:
    assert select_model("Analiza esto", []).model is None


def test_high_complexity_general_request_prefers_reasoning_capable_model() -> None:
    message = "Please explain the options. " + ("Give detailed context. " * 120)
    routing = select_model(message, INSTALLED)
    assert routing.complexity in {"high", "very_high"}
    assert routing.model == "gemma3:4b"


@pytest.mark.parametrize(
    ("task", "temperature"),
    [("coding", 0.2), ("writing", 0.7), ("reasoning", 0.3), ("general", 0.5)],
)
def test_temperature_defaults_follow_task(task: str, temperature: float) -> None:
    assert temperature_for_task(task) == temperature


def test_router_excludes_models_declared_as_embedding_only() -> None:
    installed = [{"name": "qwen2.5:3b"}, {"name": "gemma3:4b"}]
    metadata = [
        {"name": "qwen2.5:3b", "capabilities": ["embedding"]},
        {"name": "gemma3:4b", "capabilities": ["completion"]},
    ]
    routing = select_model(
        "¿Qué modelo puede responder a esta pregunta?",
        installed,
        model_metadata=metadata,
    )
    assert routing.model == "gemma3:4b"
    assert routing.candidates == ("gemma3:4b",)


def test_router_uses_exact_tag_context_and_loaded_state_to_rank_candidates() -> None:
    installed = [
        {"name": "qwen2.5:3b"},
        {"name": "qwen2.5:7b"},
        {"name": "gemma3:4b"},
    ]
    metadata = [
        {"name": "qwen2.5:3b", "capabilities": ["completion"], "context_length": 2048},
        {
            "name": "qwen2.5:7b",
            "capabilities": ["completion"],
            "context_length": 32768,
            "loaded": False,
        },
        {
            "name": "gemma3:4b",
            "capabilities": ["completion"],
            "context_length": 8192,
            "loaded": True,
        },
    ]
    routing = select_model(
        "Explica brevemente cómo funciona una API.",
        installed,
        model_metadata=metadata,
    )
    assert routing.model == "gemma3:4b"
    assert routing.candidates == ("gemma3:4b", "qwen2.5:7b")


def test_router_keeps_models_when_capabilities_are_unknown() -> None:
    installed = [{"name": "qwen2.5:3b"}, {"name": "gemma3:4b"}]
    metadata = [{"name": "qwen2.5:3b", "capabilities": None}, {"name": "gemma3:4b"}]
    routing = select_model("hola", installed, model_metadata=metadata)
    assert routing.candidates == ("qwen2.5:3b", "gemma3:4b")
