"""NEXARO Router (ADR-0032): clasificación local y elección solo entre modelos instalados."""

import pytest

from ai_gateway.router import Routing, classify_task, select_model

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


def test_rust_shadow_compares_but_keeps_python_decision(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from products.personal_ai.service import PersonalAIService

    class Provider:
        async def available_models(self) -> dict[str, object]:
            return {
                "available": True,
                "models": [
                    {"name": "qwen2.5:3b"},
                    {"name": "qwen2.5-coder:3b"},
                    {"name": "llama3.2:latest"},
                    {"name": "gemma3:4b"},
                ],
            }

    service = object.__new__(PersonalAIService)
    service._provider = Provider()
    service._router_overrides = {}
    service._router_engine = "rust_shadow"
    service._model = "qwen2.5:3b"

    monkeypatch.setattr("ai_gateway.rust_router.native_available", lambda: True)
    monkeypatch.setattr(
        "ai_gateway.rust_router.select_model_with_optional_rust",
        lambda *args, **kwargs: Routing("general", "gemma3:4b", "Rust mismatch"),
    )

    model, routing = asyncio.run(service._resolve_model("router", "Corrige este script Python"))

    assert model == "qwen2.5-coder:3b"
    assert routing["task"] == "coding"
    assert routing["model"] == "qwen2.5-coder:3b"


def test_rust_shadow_without_native_extension_keeps_python(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from products.personal_ai.service import PersonalAIService

    class Provider:
        async def available_models(self) -> dict[str, object]:
            return {"available": True, "models": [{"name": "qwen2.5:3b"}]}

    service = object.__new__(PersonalAIService)
    service._provider = Provider()
    service._router_overrides = {}
    service._router_engine = "rust_shadow"
    service._model = "qwen2.5:3b"

    monkeypatch.setattr("ai_gateway.rust_router.native_available", lambda: False)

    model, routing = asyncio.run(service._resolve_model("router", "hola"))

    # La extensión ausente no cambia la selección Python: el modelo general está instalado.
    assert model == "qwen2.5:3b"
    assert routing["fallback"] is False
    assert routing["model"] == "qwen2.5:3b"
