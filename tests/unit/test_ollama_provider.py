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


def test_pull_streams_progress_until_success() -> None:
    from ai_gateway.errors import ModelNotAvailableError

    lines = [
        {"status": "pulling manifest"},
        {"status": "downloading", "digest": "sha256:x", "total": 100, "completed": 40},
        {"status": "success"},
    ]
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content), url=str(request.url))
        return httpx.Response(200, text="\n".join(json.dumps(x) for x in lines))

    async def collect(provider: OllamaProvider, model: str) -> list[dict]:
        return [item async for item in provider.pull_model(model)]

    items = asyncio.run(collect(provider_with(handler), "phi4-mini"))
    assert seen["url"].endswith("/api/pull") and seen["model"] == "phi4-mini"
    assert [i["status"] for i in items] == ["pulling manifest", "downloading", "success"]
    assert (items[1]["total"], items[1]["completed"]) == (100, 40)

    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text=json.dumps({"error": "pull model manifest: file does not exist"})
        )

    with pytest.raises(ModelNotAvailableError):
        asyncio.run(collect(provider_with(missing), "no-existe"))

    def cut(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=json.dumps({"status": "pulling manifest"}))

    with pytest.raises(ProviderError, match="sin terminarla"):
        asyncio.run(collect(provider_with(cut), "phi4-mini"))

    with pytest.raises(ProviderError, match="500"):
        asyncio.run(collect(provider_with(lambda r: httpx.Response(500, text="boom")), "x"))


def test_delete_model_maps_status() -> None:
    calls: list[tuple[str, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request.method, body))
        return httpx.Response(404 if body["model"] == "nada" else 200)

    provider = provider_with(handler)
    assert asyncio.run(provider.delete_model("phi4-mini")) is True
    assert asyncio.run(provider.delete_model("nada")) is False
    assert calls[0] == ("DELETE", {"model": "phi4-mini"})


def test_loaded_models_maps_ps() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ps"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "qwen2.5:3b",
                        "size": 2_400_000_000,
                        "size_vram": 0,
                        "expires_at": "2026-11-30T12:05:00Z",
                        "details": {"parameter_size": "3.1B"},
                    }
                ]
            },
        )

    assert asyncio.run(provider_with(handler).loaded_models()) == [
        {
            "name": "qwen2.5:3b",
            "size_bytes": 2_400_000_000,
            "vram_bytes": 0,
            "expires_at": "2026-11-30T12:05:00Z",
            "parameter_size": "3.1B",
        }
    ]
    # Ollama sin nada cargado puede devolver null.
    assert (
        asyncio.run(
            provider_with(lambda r: httpx.Response(200, json={"models": None})).loaded_models()
        )
        == []
    )


def test_loaded_models_errors_are_provider_errors() -> None:
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(
            provider_with(lambda r: (_ for _ in ()).throw(httpx.ConnectError("c"))).loaded_models()
        )
    with pytest.raises(ProviderError):
        asyncio.run(provider_with(lambda r: httpx.Response(500)).loaded_models())


def test_loaded_models_tolerates_odd_details_and_keeps_unknown_vram() -> None:
    body = {"models": [{"name": "x", "details": 1}, {"name": "y", "details": None}]}
    models = asyncio.run(provider_with(lambda r: httpx.Response(200, json=body)).loaded_models())
    assert [(m["name"], m["parameter_size"], m["vram_bytes"]) for m in models] == [
        ("x", None, None),
        ("y", None, None),
    ]
    # Un elemento que no es un objeto es una respuesta no válida, no un fallo del panel.
    with pytest.raises(ProviderError):
        asyncio.run(
            provider_with(lambda r: httpx.Response(200, json={"models": ["x"]})).loaded_models()
        )


def test_show_model_reads_context_and_capabilities() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/show"
        assert json.loads(request.content) == {"model": "qwen2.5:3b"}
        return httpx.Response(
            200,
            json={
                "details": {"family": "qwen2"},
                "model_info": {"general.architecture": "qwen2", "qwen2.context_length": 32768},
                "capabilities": ["completion", "tools"],
            },
        )

    assert asyncio.run(provider_with(handler).show_model("qwen2.5:3b")) == {
        "context_length": 32768,
        "capabilities": ["completion", "tools"],
        "family": "qwen2",
    }


def test_show_model_without_optional_fields_says_unknown() -> None:
    # Versiones antiguas de Ollama no devuelven «capabilities».
    body = {"model_info": {"general.architecture": "llama"}}
    assert asyncio.run(provider_with(lambda r: httpx.Response(200, json=body)).show_model("x")) == {
        "context_length": None,
        "capabilities": None,
        "family": None,
    }
    with pytest.raises(ProviderError):
        asyncio.run(provider_with(lambda r: httpx.Response(404)).show_model("x"))


def test_complete_reports_prompt_tokens_reused_from_the_cache() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = {
            "message": {"content": "ok"},
            "prompt_eval_count": 1800,
            "prompt_eval_cached_count": 1650,
            "eval_count": 3,
        }
        return httpx.Response(200, json=body)

    metrics = asyncio.run(provider_with(handler).complete(REQUEST)).metrics
    assert metrics is not None
    assert (metrics.prompt_tokens, metrics.prompt_cached_tokens) == (1800, 1650)


def test_cache_count_is_unknown_with_older_ollama() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"message": {"content": "ok"}, "prompt_eval_count": 7, "eval_count": 3}
        )

    metrics = asyncio.run(provider_with(handler).complete(REQUEST)).metrics
    assert metrics is not None and metrics.prompt_cached_tokens is None  # desconocido, no 0
