"""NEXARO Router (ADR-0032): clasificación local y elección solo entre modelos instalados."""

import pytest

from ai_gateway.router import classify_task, previous_task, select_model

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
        ("```\nprint(1)\n```", "coding"),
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


def test_picks_the_preferred_installed_family() -> None:
    routing = select_model("Corrige este script Python", INSTALLED)
    assert (routing.task, routing.model, routing.fallback) == ("coding", "qwen2.5-coder:3b", False)


def test_without_a_preferred_model_it_falls_back_to_the_configured_one() -> None:
    routing = select_model("Corrige este script Python", [{"name": "qwen2.5:3b"}])
    assert routing.model is None and routing.fallback
    assert routing.to_dict("qwen2.5:3b")["model"] == "qwen2.5:3b"


def test_override_is_used_only_if_installed() -> None:
    assert select_model("hola", INSTALLED, {"general": "gemma3:4b"}).model == "gemma3:4b"
    # Configurado pero no instalado: se ignora y siguen las preferencias por familia.
    assert select_model("hola", INSTALLED, {"general": "mistral:7b"}).model == "qwen2.5:3b"


def test_no_installed_models_means_configured_model() -> None:
    assert select_model("Analiza esto", []).model is None


@pytest.mark.parametrize(
    "follow_up",
    [
        "No funciona, me da NameError: name re is not defined. Corrígelo",
        "Los tests fallan, arréglalo",
        "Ahora añade 3 casos más",
    ],
)
def test_follow_up_keeps_the_conversation_task(follow_up: str) -> None:
    previous = previous_task(["Crea una función validar_email en Python con tests pytest"])
    routing = select_model(follow_up, INSTALLED, previous=previous)
    assert routing.task == "coding"
    assert routing.model == "qwen2.5-coder:3b"
    assert "Continúa la tarea" in routing.reason


def test_small_talk_after_code_is_still_general() -> None:
    routing = select_model("¿Qué tal estás?", INSTALLED, previous="coding")
    assert routing.task == "general"
    assert "Continúa" not in routing.reason


def test_a_clear_new_task_wins_over_the_previous_one() -> None:
    routing = select_model("Redacta un correo para el cliente", INSTALLED, previous="coding")
    assert routing.task == "writing"


def test_explicit_task_is_never_overridden_by_continuity() -> None:
    routing = select_model("arréglalo", INSTALLED, task="writing", previous="coding")
    assert routing.task == "writing"


def test_previous_task_uses_the_most_recent_clear_signal() -> None:
    assert previous_task([]) is None
    assert previous_task(["hola", "gracias"]) is None
    assert previous_task(["Redacta un correo", "Depura este script", "gracias"]) == "coding"
    # Solo los últimos mensajes cuentan: una tarea muy antigua no se arrastra.
    assert previous_task(["Depura este script", "hola", "vale", "gracias"]) is None
