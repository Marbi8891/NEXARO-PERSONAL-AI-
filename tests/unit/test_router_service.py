"""El router vuelve a seleccionar el modelo por temática en cada turno."""

import asyncio
from typing import Any

from products.personal_ai.service import PersonalAIService


class Provider:
    async def available_models(self) -> dict[str, Any]:
        return {
            "available": True,
            "models": [
                {"name": "qwen2.5:3b"},
                {"name": "qwen2.5-coder:3b"},
                {"name": "llama3.2:latest"},
                {"name": "gemma3:4b"},
            ],
        }


def _service() -> PersonalAIService:
    service = object.__new__(PersonalAIService)
    service._provider = Provider()  # type: ignore[assignment]
    service._router_overrides = {}
    service._model = "qwen2.5:3b"
    return service


def test_router_switches_model_when_topic_changes_in_same_conversation() -> None:
    service = _service()

    async def route(message: str) -> tuple[str | None, dict[str, Any] | None]:
        return await service._resolve_model("router", message, "same-conversation")

    coding, coding_info = asyncio.run(route("Depura este script Python"))
    general, general_info = asyncio.run(route("¿Qué tiempo hace hoy?"))
    cyber, cyber_info = asyncio.run(route("Analiza esta vulnerabilidad SQL injection"))

    assert coding == "qwen2.5-coder:3b"
    assert coding_info is not None and coding_info["task"] == "coding"
    assert general == "qwen2.5:3b"
    assert general_info is not None and general_info["task"] == "general"
    assert cyber == "qwen2.5:3b"
    assert cyber_info is not None and cyber_info["task"] == "cybersecurity"


def test_explicit_model_is_not_overridden_by_topic_router() -> None:
    service = _service()
    model, routing = asyncio.run(
        service._resolve_model("llama3.2:latest", "Depura este script", "conversation")
    )
    assert model == "llama3.2:latest"
    assert routing is None


def test_router_uses_configured_default_when_no_topic_model_is_installed() -> None:
    class EmptyProvider:
        async def available_models(self) -> dict[str, Any]:
            return {"available": True, "models": [{"name": "mistral:7b"}]}

    service = _service()
    service._provider = EmptyProvider()  # type: ignore[assignment]
    model, routing = asyncio.run(
        service._resolve_model("router", "Analiza una vulnerabilidad XSS", "conversation")
    )
    assert model is None
    assert routing is not None and routing["fallback"] is True
    assert routing["model"] == "qwen2.5:3b"
