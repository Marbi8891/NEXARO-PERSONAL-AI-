import asyncio
import json

import httpx
import pytest

from ai_gateway.errors import ProviderError, ProviderTimeoutError, ProviderUnavailableError
from ai_gateway.providers.ollama import OllamaProvider
from ai_gateway.schemas import ChatMessage, CompletionRequest

REQUEST = CompletionRequest(
    model="m", messages=[ChatMessage(role="user", content="hola")], max_output_tokens=50
)


def provider_with(handler) -> OllamaProvider:
    return OllamaProvider("http://ollama:11434/", transport=httpx.MockTransport(handler))


def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def test_complete_maps_response_tokens_and_options() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content), url=str(request.url))
        return httpx.Response(
            200, json={"message": {"content": "ok"}, "prompt_eval_count": 7, "eval_count": 3}
        )

    result = asyncio.run(provider_with(handler).complete(REQUEST))

    assert (result.content, result.provider, result.input_tokens, result.output_tokens) == (
        "ok",
        "ollama",
        7,
        3,
    )
    assert seen["url"] == "http://ollama:11434/api/chat"
    assert seen["options"] == {"num_predict": 50} and seen["stream"] is False


@pytest.mark.parametrize(
    ("handler", "error"),
    [
        (raises(httpx.ReadTimeout("t")), ProviderTimeoutError),
        (raises(httpx.ConnectError("c")), ProviderUnavailableError),
        (lambda r: httpx.Response(500), ProviderError),
        (lambda r: httpx.Response(200, json={"sin": "message"}), ProviderError),
    ],
)
def test_failures_are_mapped_to_provider_errors(handler, error) -> None:
    with pytest.raises(error):
        asyncio.run(provider_with(handler).complete(REQUEST))


def test_health() -> None:
    assert asyncio.run(provider_with(lambda r: httpx.Response(200, json={})).health()) is True
    assert asyncio.run(provider_with(lambda r: httpx.Response(503)).health()) is False


def test_list_models_maps_tags() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "qwen2.5:3b",
                        "size": 1_900_000_000,
                        "details": {"parameter_size": "3.1B", "quantization_level": "Q4_K_M"},
                    },
                    {"name": "sin-detalles:latest"},
                ]
            },
        )

    models = asyncio.run(provider_with(handler).list_models())

    assert models[0] == {
        "name": "qwen2.5:3b",
        "size_bytes": 1_900_000_000,
        "parameter_size": "3.1B",
        "quantization": "Q4_K_M",
    }
    assert models[1]["name"] == "sin-detalles:latest" and models[1]["size_bytes"] is None


def test_list_models_errors_are_mapped() -> None:
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(provider_with(raises(httpx.ConnectError("x"))).list_models())
    with pytest.raises(ProviderError):
        asyncio.run(
            provider_with(lambda request: httpx.Response(200, json={"otro": 1})).list_models()
        )


def test_temperature_is_sent_only_when_set() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "ok"}})

    provider = provider_with(handler)
    asyncio.run(provider.complete(REQUEST.model_copy(update={"temperature": 0.2})))
    asyncio.run(provider.complete(REQUEST))
    assert seen[0]["options"] == {"num_predict": 50, "temperature": 0.2}
    assert seen[1]["options"] == {"num_predict": 50}  # sin temperatura: la del modelo
