"""NEXARO Router dentro del chat (ADR-0049): decide en cada turno con el inventario real del
proveedor, recuerda qué modelo respondió en cada conversación (coste de cambio) y no registra el
texto de los mensajes."""

import asyncio
import logging
from typing import Any

import pytest

from ai_gateway.model_catalog import ModelInventory
from ai_gateway.router import DISCARD_REASONS
from products.personal_ai import service as service_module
from products.personal_ai.service import PersonalAIService


class Provider:
    def __init__(self) -> None:
        self.models = [
            {"name": "qwen2.5:3b", "parameter_size": "3.1B"},
            {"name": "qwen2.5-coder:3b", "parameter_size": "3.1B"},
            {"name": "llama3.2:latest", "parameter_size": "3.2B"},
            {"name": "gemma3:4b", "parameter_size": "4.3B"},
            {"name": "deepseek-r1:14b", "parameter_size": "14.8B"},
        ]
        self.paused: list[str] = []

    async def available_models(self) -> dict[str, Any]:
        return {
            "available": True,
            "selectable": True,
            "provider": "ollama",
            "default_model": "qwen2.5:3b",
            "models": self.models,
        }

    def paused_models(self) -> list[str]:
        return self.paused


def _service(provider: Provider | None = None) -> PersonalAIService:
    service = object.__new__(PersonalAIService)
    service._provider = provider or Provider()  # type: ignore[assignment]
    service._router_overrides = {}
    service._router_weights = None
    service._router_threshold = None
    service._router_max_params_b = None
    service._model = "qwen2.5:3b"
    service._inventory = ModelInventory(service._provider)
    service._last_models = service_module.OrderedDict()
    service._recent_routing = service_module.deque(maxlen=50)
    return service


def turn(service: PersonalAIService, message: str, conversation: str = "c1", **kw: Any) -> Any:
    model, fallbacks, view = asyncio.run(
        service._resolve_model("router", message, conversation, **kw)
    )
    if model is not None:
        service._remember_model(conversation, model)  # lo que hace el chat al terminar
    return model, fallbacks, view


def test_model_changes_between_turns_only_when_the_topic_needs_it() -> None:
    service = _service()
    assert turn(service, "Escribe una función en Python")[0] == "qwen2.5-coder:3b"
    model, _, view = turn(service, "Añádele un test con pytest")
    assert model == "qwen2.5-coder:3b" and view["reason_code"] == "kept"
    model, _, view = turn(service, "Explícame qué es la inflación y por qué suben los precios")
    assert model == "qwen2.5:3b" and view["switched"] is True
    assert view["previous"] == "qwen2.5-coder:3b"
    model, _, view = turn(service, "Redacta un correo a mi casero")
    assert model == "qwen2.5:3b" and view["switched"] is False  # sirve y conserva la caché
    assert turn(service, "Vuelve al código: corrige el script")[0] == "qwen2.5-coder:3b"


def test_each_conversation_has_its_own_previous_model() -> None:
    service = _service()
    turn(service, "Corrige este script Python", "a")
    _, _, view = turn(service, "hola", "b")
    assert view["previous"] is None


def test_explicit_model_is_never_routed_nor_given_a_fallback() -> None:
    model, fallbacks, view = asyncio.run(
        _service()._resolve_model("llama3.2:latest", "Depura este script", "c")
    )
    assert (model, fallbacks, view) == ("llama3.2:latest", None, None)


def test_without_compatible_models_the_configured_chain_is_used() -> None:
    provider = Provider()
    provider.models = [{"name": "deepseek-r1:14b", "parameter_size": "14.8B"}]
    model, fallbacks, view = turn(_service(provider), "Analiza una vulnerabilidad XSS")
    assert model is None and fallbacks is None
    assert view["fallback"] is True and view["model"] == "qwen2.5:3b"


def test_paused_model_is_skipped() -> None:
    provider = Provider()
    provider.paused = ["qwen2.5-coder:3b"]
    model, _, view = turn(_service(provider), "Corrige este script Python")
    assert model != "qwen2.5-coder:3b"
    assert view["discarded"] == [
        {"model": "qwen2.5-coder:3b", "reason": DISCARD_REASONS["unavailable"]},
        {"model": "deepseek-r1:14b", "reason": DISCARD_REASONS["reasoning_trace"]},
    ]


def test_user_preferences_and_fallback_switch() -> None:
    service = _service()
    model, fallbacks, view = turn(
        service,
        "Redacta un correo",
        preferences={"writing": "gemma3:4b", "nope": "x"},  # temática desconocida: se ignora
        allow_fallback=False,
    )
    assert model == "gemma3:4b" and view["reason_code"] == "user_preference"
    assert fallbacks == []


def test_memory_of_previous_models_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_module, "ROUTER_MEMORY_LIMIT", 2)
    service = _service()
    for conversation in ("a", "b", "c"):
        service._remember_model(conversation, "qwen2.5:3b")
    assert list(service._last_models) == ["b", "c"]


def test_router_log_has_metadata_but_never_the_message(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="nexaro.chat")
    turn(_service(), "Corrige este script Python con la clave sk-secreta-123")
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("router "))
    assert "task=coding" in line and "model=qwen2.5-coder:3b" in line
    assert "sk-secreta" not in line and "script" not in line


def test_router_status_separates_declared_and_measured() -> None:
    status = asyncio.run(_service().router_status())
    models = {m["name"]: m for m in status["models"]}
    assert models["qwen2.5-coder:3b"]["declared"]["specialties"]["coding"] == "specialist"
    assert models["qwen2.5:3b"]["measured"]["parameters_b"] == 3.1
    assert models["deepseek-r1:14b"]["excluded"] is not None
    assert models["qwen2.5:3b"]["excluded"] is None
    assert status["config"]["weights"]["switch"] == 0.2
