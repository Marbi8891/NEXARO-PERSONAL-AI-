"""Respaldo por modelo del router en el gateway (ADR-0049): solo modelos instalados, solo antes de
emitir contenido, sin bucles, con cortacircuitos por modelo, y nunca para una elección explícita."""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from ai_gateway.errors import (
    ModelNotAvailableError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.schemas import ChatMessage, CompletionRequest, CompletionResult, StreamChunk

INSTALLED = ["qwen2.5-coder:3b", "qwen2.5:3b", "llama3.2:latest"]


class Provider:
    """Lista modelos y falla por modelo según `behaviour`: una excepción, «empty» (termina sin
    responder) o «partial» (emite y se corta)."""

    name = "local"

    def __init__(self) -> None:
        self.installed = list(INSTALLED)
        self.behaviour: dict[str, Any] = {}
        self.calls: list[str] = []
        self.clock = 0.0

    async def list_models(self) -> list[dict[str, Any]]:
        return [{"name": n} for n in self.installed]

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        self.calls.append(request.model)
        error = self.behaviour.get(request.model)
        if isinstance(error, Exception):
            raise error
        return CompletionResult(content=request.model, model=request.model, provider=self.name)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        self.calls.append(request.model)
        behaviour = self.behaviour.get(request.model)
        if isinstance(behaviour, Exception):
            raise behaviour
        if behaviour == "empty":
            return
        yield StreamChunk(content=request.model)
        if behaviour == "partial":
            raise ProviderTimeoutError("cortado")
        yield StreamChunk(done=True)

    async def health(self) -> bool:
        return True


async def no_sleep(_: float) -> None:
    return None


def make(provider: Provider, **policy: Any) -> Gateway:
    return Gateway(
        {"local": provider},
        [Route("local", "qwen2.5:3b")],
        GatewayPolicy(**{"max_retries": 0, "breaker_threshold": 2, **policy}),
        sleep=no_sleep,
        clock=lambda: provider.clock,
    )


def req(model: str, fallbacks: list[str] | None) -> CompletionRequest:
    return CompletionRequest(
        model="ignored",
        messages=[ChatMessage(role="user", content="hola")],
        model_override=model,
        model_fallbacks=fallbacks,
    )


def collect(gateway: Gateway, request: CompletionRequest) -> list[StreamChunk]:
    async def run() -> list[StreamChunk]:
        return [chunk async for chunk in gateway.stream(request)]

    return asyncio.run(run())


FALLBACKS = ["qwen2.5:3b", "llama3.2:latest"]


def test_complete_uses_the_next_model_when_the_chosen_one_fails() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    result = asyncio.run(make(provider).complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert result.content == "qwen2.5:3b"
    assert result.metrics is not None
    assert (result.metrics.model, result.metrics.fallbacks_used) == ("qwen2.5:3b", 1)
    assert provider.calls == ["qwen2.5-coder:3b", "qwen2.5:3b"]


def test_explicit_choice_has_no_fallback() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(make(provider).complete(req("qwen2.5-coder:3b", None)))
    assert provider.calls == ["qwen2.5-coder:3b"]


def test_fallbacks_that_are_not_installed_are_skipped_and_duplicates_removed() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderError("500")
    chain = ["codellama:7b", "qwen2.5-coder:3b", "llama3.2"]  # «llama3.2» = llama3.2:latest
    result = asyncio.run(make(provider).complete(req("qwen2.5-coder:3b", chain)))
    assert result.content == "llama3.2"
    assert provider.calls == ["qwen2.5-coder:3b", "llama3.2"]


def test_every_model_failing_raises_the_last_error_after_one_try_each() -> None:
    provider = Provider()
    provider.behaviour = dict.fromkeys(INSTALLED, ProviderTimeoutError("lento"))
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(make(provider).complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert len(provider.calls) == 3


def test_model_removed_mid_way_moves_on_for_the_router() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ModelNotAvailableError("borrado")
    result = asyncio.run(make(provider).complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert result.content == "qwen2.5:3b"


def test_provider_down_opens_the_provider_breaker_and_stops_the_chain() -> None:
    provider = Provider()
    provider.behaviour = dict.fromkeys(INSTALLED, ProviderUnavailableError("caído"))
    gateway = make(provider, breaker_threshold=1)
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(gateway.complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert provider.calls == ["qwen2.5-coder:3b"]  # el resto, denegados: proveedor en pausa


def test_stream_falls_back_only_before_emitting() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    chunks = collect(make(provider), req("qwen2.5-coder:3b", FALLBACKS))
    assert [c.content for c in chunks if c.content] == ["qwen2.5:3b"]
    assert chunks[-1].metrics is not None and chunks[-1].metrics.fallbacks_used == 1

    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = "partial"
    with pytest.raises(ProviderTimeoutError):
        collect(make(provider), req("qwen2.5-coder:3b", FALLBACKS))
    assert provider.calls == ["qwen2.5-coder:3b"]  # ya había contenido: no se cambia de modelo


def test_stream_that_ends_without_any_answer_counts_as_a_failure() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = "empty"
    chunks = collect(make(provider), req("qwen2.5-coder:3b", FALLBACKS))
    assert chunks[-1].metrics is not None and chunks[-1].metrics.model == "qwen2.5:3b"


def test_model_breaker_opens_after_repeated_failures_and_recovers_after_cooldown() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    gateway = make(provider, breaker_threshold=2, breaker_cooldown_seconds=30)
    for _ in range(2):
        asyncio.run(gateway.complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert gateway.paused_models() == ["qwen2.5-coder:3b"]
    provider.calls.clear()
    asyncio.run(gateway.complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert provider.calls == ["qwen2.5:3b"]  # en pausa: ni se intenta

    provider.clock = 31  # cooldown cumplido: una sonda
    provider.behaviour.clear()
    provider.calls.clear()
    asyncio.run(gateway.complete(req("qwen2.5-coder:3b", FALLBACKS)))
    assert provider.calls == ["qwen2.5-coder:3b"] and gateway.paused_models() == []


def test_explicit_requests_never_pause_a_model() -> None:
    provider = Provider()
    provider.behaviour["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    gateway = make(provider, breaker_threshold=1)
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(gateway.complete(req("qwen2.5-coder:3b", None)))
    assert gateway.paused_models() == []


def test_fallback_list_is_bounded_by_the_schema() -> None:
    with pytest.raises(ValueError):
        req("a", ["b", "c", "d", "e"])
