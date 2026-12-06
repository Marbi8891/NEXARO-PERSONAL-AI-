"""Modelo fijado por conversación (ADR-0047): memoria acotada y sin efecto fuera del router."""

import asyncio
from typing import Any

from products.personal_ai import service as module
from products.personal_ai.service import PersonalAIService


class Provider:
    async def available_models(self) -> dict[str, Any]:
        return {"available": True, "models": [{"name": "qwen2.5:3b"}, {"name": "qwen2.5-coder:3b"}]}


def _service() -> PersonalAIService:
    service = object.__new__(PersonalAIService)
    service._provider = Provider()  # type: ignore[assignment]
    service._router_overrides = {}
    service._router_pins = module.OrderedDict()
    service._model = "qwen2.5:3b"
    return service


def test_pins_are_bounded_and_forget_the_least_recent(monkeypatch: Any) -> None:
    monkeypatch.setattr(module, "ROUTER_PIN_LIMIT", 3)
    service = _service()

    async def route(conversation: str, message: str) -> str | None:
        model, _ = await service._resolve_model("router", message, conversation)
        return model

    for name in ("a", "b", "c"):
        asyncio.run(route(name, "Depura este script"))
    asyncio.run(route("a", "hola"))  # «a» pasa a ser la más reciente
    asyncio.run(route("d", "hola"))  # entra «d» y sale la menos reciente: «b»
    assert list(service._router_pins) == ["c", "a", "d"]
    # «b» se olvidó: su siguiente turno vuelve a elegir según el mensaje.
    assert asyncio.run(route("b", "hola")) == "qwen2.5:3b"


def test_without_router_nothing_is_pinned() -> None:
    service = _service()
    model, routing = asyncio.run(service._resolve_model("qwen2.5:3b", "Depura", "a"))
    assert (model, routing) == ("qwen2.5:3b", None)
    assert not service._router_pins


def test_only_coding_only_families_count_as_specialists() -> None:
    assert module._coding_specialist("qwen2.5-coder:3b")
    assert module._coding_specialist("DeepSeek-Coder:6.7b")
    assert module._coding_specialist("codellama")
    assert not module._coding_specialist("qwen2.5:3b")
    assert not module._coding_specialist("llama3.2:3b")


def test_specialist_pin_is_kept_when_no_general_model_is_installed() -> None:
    class CoderOnly:
        async def available_models(self) -> dict[str, Any]:
            return {"available": True, "models": [{"name": "qwen2.5-coder:3b"}]}

    service = _service()
    service._provider = CoderOnly()  # type: ignore[assignment]
    asyncio.run(service._resolve_model("router", "Depura este script", "a"))
    model, routing = asyncio.run(service._resolve_model("router", "hola", "a"))
    # Sin modelo general instalado no hay a qué cambiar: se conserva el fijado.
    assert model == "qwen2.5-coder:3b"
    assert routing is not None and routing["pinned"] is True
