"""ColibriProvider contra un transporte HTTP simulado (ADR-0061).

Las respuestas imitan las de `coli serve` 2.4.0, tomadas de su servidor real (ver
tests/integration/test_colibri_live.py, que lo ejecuta). Esto prueba el cliente, no Colibrì.
"""

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from typing import Any, cast

import httpx
import pytest

from ai_gateway.errors import (
    ModelNotAvailableError,
    ProviderError,
    ProviderHTTPError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai_gateway.providers.colibri import ColibriProvider
from ai_gateway.schemas import ChatMessage, CompletionRequest, StreamChunk

BASE = "http://127.0.0.1:8000"
MODEL = "glm-5.2-colibri"

Handler = Callable[[httpx.Request], httpx.Response]


def provider(handler: Handler, **kwargs: Any) -> ColibriProvider:
    return ColibriProvider(BASE + "/", transport=httpx.MockTransport(handler), **kwargs)


def request(**kwargs: Any) -> CompletionRequest:
    return CompletionRequest(
        model=MODEL, messages=[ChatMessage(role="user", content="hola")], **kwargs
    )


def error(status: int, code: str, kind: str = "invalid_request_error") -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"message": "x", "type": kind, "param": None, "code": code}}
    )


def chunk(delta: dict[str, Any] | None = None, finish: str | None = None, **extra: Any) -> str:
    choices = [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": finish}]
    return "data: " + json.dumps({"object": "chat.completion.chunk", "choices": choices, **extra})


def sse(*lines: str) -> httpx.Response:
    body = "\n\n".join(lines) + "\n\n"
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=body)


STREAM_OK = (
    chunk({"role": "assistant", "content": ""}, usage=None),
    ": keepalive",
    chunk({"reasoning_content": "pienso..."}, usage=None),
    chunk({"content": "Hola"}, usage=None),
    chunk({"content": " mundo"}, usage=None),
    chunk({}, "stop", usage=None),
    chunk(None, usage={"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}),
    "data: [DONE]",
)


async def collect(p: ColibriProvider, req: CompletionRequest) -> list[StreamChunk]:
    return [c async for c in p.stream(req)]


# --- inicialización y ciclo de vida ----------------------------------------------------------


def test_sends_bearer_key_only_when_configured() -> None:
    seen: list[str | None] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.headers.get("authorization"))
        return httpx.Response(200, json={"status": "ok"})

    assert asyncio.run(provider(handler, api_key="secreto").health())
    assert asyncio.run(provider(handler).health())
    assert seen == ["Bearer secreto", None]


def test_strips_trailing_slash_and_uses_real_endpoints() -> None:
    paths: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        paths.append(str(r.url))
        return httpx.Response(200, json={"object": "list", "data": [{"id": MODEL}]})

    asyncio.run(provider(handler).list_models())
    assert paths == [f"{BASE}/v1/models"]


def test_does_not_follow_redirects() -> None:
    """Una redirección no puede llevar los prompts a otro host."""
    calls: list[str] = []

    def handler(r: httpx.Request) -> httpx.Response:
        calls.append(str(r.url))
        return httpx.Response(302, headers={"location": "https://example.com/v1/chat/completions"})

    with pytest.raises(ProviderHTTPError) as info:
        asyncio.run(provider(handler).complete(request()))
    assert info.value.status == 302
    assert calls == [f"{BASE}/v1/chat/completions"]


def test_closed_client_refuses_new_requests() -> None:
    async def scenario() -> None:
        p = provider(lambda r: httpx.Response(200, json={"status": "ok"}))
        await p.aclose()
        with pytest.raises(RuntimeError):
            await p.complete(request())

    asyncio.run(scenario())


# --- health, modelos ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("response", "healthy"),
    [
        (httpx.Response(200, json={"status": "ok"}), True),
        (httpx.Response(503, json={"status": "restarting"}), False),
        (httpx.Response(200, json={"status": "engine_down"}), False),
        (httpx.Response(200, content=b"<html>"), False),
        (httpx.Response(403, json={"error": {"code": "forbidden"}}), False),
    ],
)
def test_health(response: httpx.Response, healthy: bool) -> None:
    assert asyncio.run(provider(lambda r: response).health()) is healthy


def test_health_is_false_when_unreachable() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    assert asyncio.run(provider(handler).health()) is False


def test_list_models_uses_ollama_keys_without_inventing_sizes() -> None:
    body = {
        "object": "list",
        "data": [{"id": MODEL, "object": "model", "owned_by": "colibri", "context_length": 65536}],
        "models": [{"name": MODEL}],
    }
    models = asyncio.run(provider(lambda r: httpx.Response(200, json=body)).list_models())
    assert models == [
        {"name": MODEL, "size_bytes": None, "parameter_size": None, "quantization": None}
    ]


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (httpx.Response(200, json={"object": "list"}), ProviderError),
        (httpx.Response(200, json={"data": "x"}), ProviderError),
        (httpx.Response(200, content=b"no-json"), ProviderError),
        (error(401, "invalid_api_key", "authentication_error"), ProviderHTTPError),
    ],
)
def test_list_models_errors(response: httpx.Response, error_type: type[Exception]) -> None:
    with pytest.raises(error_type):
        asyncio.run(provider(lambda r: response).list_models())


def test_list_models_unavailable_and_timeout() -> None:
    def refused(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def slow(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(provider(refused).list_models())
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider(slow).list_models())


def test_show_model_reports_declared_context_and_colibri_capabilities() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.path == "/v1/models/glm-5.2-colibri"
        return httpx.Response(
            200, json={"id": MODEL, "capabilities": ["chat", "systemone"], "context_length": 65536}
        )

    details = asyncio.run(provider(handler).show_model(MODEL))
    assert details == {
        "context_length": 65536,
        "capabilities": ["chat", "systemone"],
        "family": None,
    }


def test_show_model_without_context_and_unknown_model() -> None:
    details = asyncio.run(
        provider(lambda r: httpx.Response(200, json={"id": MODEL})).show_model(MODEL)
    )
    assert details["context_length"] is None and details["capabilities"] is None
    # El Gateway trata ProviderError como «sin datos»: nunca ModelNotAvailableError aquí.
    with pytest.raises(ProviderError):
        asyncio.run(provider(lambda r: error(404, "not_found")).show_model("otro"))


def test_show_model_escapes_the_model_name() -> None:
    def handler(r: httpx.Request) -> httpx.Response:
        assert r.url.raw_path == b"/v1/models/a%2F..%2Fhealth"
        return httpx.Response(200, json={"id": "a/../health"})

    asyncio.run(provider(handler).show_model("a/../health"))


def test_loaded_models_follow_engine_state() -> None:
    def alive(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, json={"data": [{"id": MODEL}]})

    loaded = asyncio.run(provider(alive).loaded_models())
    assert [m["name"] for m in loaded] == [MODEL] and loaded[0]["vram_bytes"] is None

    restarting = provider(lambda r: httpx.Response(503, json={"status": "restarting"}))
    assert asyncio.run(restarting.loaded_models()) == []


def test_no_model_management_methods() -> None:
    """Colibrì no descarga ni borra modelos por HTTP: el Gateway debe responder que no puede."""
    p = provider(lambda r: httpx.Response(200))
    for method in ("pull_model", "delete_model", "embed"):
        assert not hasattr(p, method)


# --- generación --------------------------------------------------------------------------------


def test_complete_sends_supported_parameters_and_reads_usage() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(
            200,
            json={
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "Hola", "refusal": None},
                        "finish_reason": "length",
                    }
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            },
        )

    result = asyncio.run(provider(handler).complete(request(max_output_tokens=64, temperature=0.2)))
    assert sent == [
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": "hola"}],
            "stream": False,
            "max_tokens": 64,
            "temperature": 0.2,
        }
    ]
    assert result.content == "Hola" and result.provider == "colibri" and result.model == MODEL
    assert (result.input_tokens, result.output_tokens) == (7, 3)
    assert result.metrics is not None and result.metrics.done_reason == "length"
    assert result.metrics.generation_ms is None  # Colibrì no lo informa: no se inventa


def test_complete_omits_unset_parameters() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    result = asyncio.run(provider(handler).complete(request()))
    assert set(sent[0]) == {"model", "messages", "stream"}
    assert result.input_tokens is None and result.output_tokens is None


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (error(404, "model_not_found"), ModelNotAvailableError),
        (error(429, "queue_full", "rate_limit_error"), ProviderUnavailableError),
        (error(429, "queue_timeout", "rate_limit_error"), ProviderUnavailableError),
        (httpx.Response(503, json={"status": "restarting"}), ProviderUnavailableError),
        (error(500, "engine_error", "server_error"), ProviderHTTPError),
        (error(400, "context_length_exceeded"), ProviderHTTPError),
        (error(400, "unsupported_parameter"), ProviderHTTPError),
        (error(404, "not_found"), ProviderHTTPError),  # ruta equivocada, no modelo
        (httpx.Response(401, content=b"denied"), ProviderHTTPError),
    ],
)
def test_complete_translates_http_errors(
    response: httpx.Response, error_type: type[Exception]
) -> None:
    with pytest.raises(error_type):
        asyncio.run(provider(lambda r: response).complete(request()))


def test_http_error_keeps_status_and_short_detail_for_logs() -> None:
    long = {"error": {"message": "y" * 1000, "type": "server_error", "code": "engine_error"}}
    with pytest.raises(ProviderHTTPError) as info:
        asyncio.run(provider(lambda r: httpx.Response(500, json=long)).complete(request()))
    assert info.value.status == 500 and len(info.value.detail) == 300


def test_model_not_found_message_is_for_the_user_without_internals() -> None:
    with pytest.raises(ModelNotAvailableError) as info:
        asyncio.run(provider(lambda r: error(404, "model_not_found")).complete(request()))
    assert MODEL in str(info.value) and "127.0.0.1" not in str(info.value)


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"choices": [{"message": {"content": None}}]},
        {"choices": [{"message": {}}]},
        {"nothing": True},
        ["not", "an", "object"],
    ],
)
def test_complete_rejects_invalid_responses(body: Any) -> None:
    with pytest.raises(ProviderError):
        asyncio.run(provider(lambda r: httpx.Response(200, json=body)).complete(request()))


def test_complete_timeout_and_connection_errors() -> None:
    def slow(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider(slow).complete(request()))
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(provider(refused).complete(request()))


def test_request_timeout_comes_from_the_gateway_policy() -> None:
    seen: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        seen.append(r.extensions["timeout"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    asyncio.run(provider(handler, default_timeout=50).complete(request(timeout_seconds=600)))
    asyncio.run(provider(handler, default_timeout=50).complete(request()))
    assert seen[0]["read"] == 600 and seen[1]["read"] == 50
    assert seen[0]["connect"] == 5


# --- streaming ---------------------------------------------------------------------------------


def test_stream_emits_only_answer_text_and_final_metrics() -> None:
    sent: list[dict[str, Any]] = []

    def handler(r: httpx.Request) -> httpx.Response:
        sent.append(json.loads(r.content))
        return sse(*STREAM_OK)

    chunks = asyncio.run(collect(provider(handler), request()))
    assert [c.content for c in chunks if not c.done] == ["Hola", " mundo"]
    final = chunks[-1]
    assert final.done and final.metrics is not None
    assert (final.metrics.prompt_tokens, final.metrics.tokens) == (7, 2)
    assert final.metrics.done_reason == "stop"
    assert final.metrics.ttft_ms is not None and final.metrics.total_ms is not None
    assert final.metrics.generation_ms is not None
    assert sent[0]["stream"] is True and sent[0]["stream_options"] == {"include_usage": True}


def test_stream_without_done_marker_is_incomplete() -> None:
    handler = lambda r: sse(chunk({"content": "Hola"}))  # noqa: E731
    with pytest.raises(ProviderError, match="sin terminar"):
        asyncio.run(collect(provider(handler), request()))


def test_stream_error_event_is_a_provider_error() -> None:
    bad = 'data: {"error": {"message": "x", "type": "server_error", "code": "engine_error"}}'
    with pytest.raises(ProviderHTTPError):
        asyncio.run(collect(provider(lambda r: sse(bad, "data: [DONE]")), request()))


@pytest.mark.parametrize("line", ["data: {no-json", "data: [1, 2]", 'data: {"choices": [1]}'])
def test_stream_invalid_chunks(line: str) -> None:
    with pytest.raises(ProviderError):
        asyncio.run(collect(provider(lambda r: sse(line, "data: [DONE]")), request()))


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (error(404, "model_not_found"), ModelNotAvailableError),
        (error(429, "queue_full", "rate_limit_error"), ProviderUnavailableError),
        (error(400, "context_length_exceeded"), ProviderHTTPError),
    ],
)
def test_stream_errors_before_headers(
    response: httpx.Response, error_type: type[Exception]
) -> None:
    with pytest.raises(error_type):
        asyncio.run(collect(provider(lambda r: response), request()))


def test_stream_timeout_and_connection_errors() -> None:
    def slow(r: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(collect(provider(slow), request()))
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(collect(provider(refused), request()))


class _TrackedStream(httpx.AsyncByteStream):
    """Cuerpo SSE que se queda abierto tras el primer fragmento y anota si se cerró."""

    def __init__(self) -> None:
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield (chunk({"content": "Hola"}) + "\n\n").encode()
        await asyncio.sleep(3600)  # un modelo lento: solo termina si se cancela
        yield b"data: [DONE]\n\n"

    async def aclose(self) -> None:
        self.closed = True


def test_consumer_stopping_closes_the_connection() -> None:
    """Cerrar la conexión es lo que hace que Colibrì cancele la generación."""
    body = _TrackedStream()

    async def scenario() -> None:
        p = provider(lambda r: httpx.Response(200, stream=body))
        stream = cast(AsyncGenerator[StreamChunk, None], p.stream(request()))
        first = await stream.__anext__()
        assert first.content == "Hola"
        await stream.aclose()  # p. ej. el usuario pulsa «Detener»
        await p.aclose()

    asyncio.run(scenario())
    assert body.closed


def test_task_cancellation_closes_the_connection() -> None:
    body = _TrackedStream()

    async def scenario() -> None:
        p = provider(lambda r: httpx.Response(200, stream=body))
        received: list[str] = []

        async def consume() -> None:
            async for c in p.stream(request()):
                received.append(c.content)

        task = asyncio.create_task(consume())
        while not received:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await p.aclose()

    asyncio.run(scenario())
    assert body.closed
