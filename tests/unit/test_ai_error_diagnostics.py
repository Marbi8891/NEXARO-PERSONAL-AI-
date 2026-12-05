"""Diagnóstico de fallos de IA: cada causa real (modelo no descargado, sin memoria, timeout, Ollama
caído, error HTTP) llega distinta al usuario y queda registrada en los logs, sin filtrar detalles
internos. Antes todas se mostraban como «Error al consultar el servicio de IA» y no se registraba
nada."""

import asyncio
import json
import logging

import httpx
import pytest

from ai_gateway.errors import (
    ModelNotAvailableError,
    PolicyError,
    ProviderError,
    ProviderHTTPError,
    ProviderResourceError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    describe_error,
)
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.providers.ollama import OllamaProvider
from ai_gateway.providers.ollama.provider import strip_thinking
from ai_gateway.schemas import ChatMessage, CompletionRequest

REQUEST = CompletionRequest(
    model="deepseek-r1:14b", messages=[ChatMessage(role="user", content="x")]
)


def provider_with(handler) -> OllamaProvider:
    return OllamaProvider("http://ollama:11434/", transport=httpx.MockTransport(handler))


def ollama_error(status: int, text: str):
    return lambda request: httpx.Response(status, json={"error": text})


def raises(exc: Exception):
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


# ------------------------------------------------------------------ proveedor Ollama


@pytest.mark.parametrize(
    ("handler", "error"),
    [
        (
            ollama_error(404, 'model "deepseek-r1:14b" not found, try pulling it first'),
            ModelNotAvailableError,
        ),
        (
            ollama_error(
                500, "model requires more system memory (9.1 GiB) than is available (5.8 GiB)"
            ),
            ProviderResourceError,
        ),
        (
            ollama_error(500, "llama runner process has terminated: signal: killed"),
            ProviderResourceError,
        ),
        (ollama_error(500, "unexpected server error"), ProviderHTTPError),
        (ollama_error(503, "server busy"), ProviderHTTPError),
        (lambda r: httpx.Response(502, text="<html>bad gateway</html>"), ProviderHTTPError),
        (raises(httpx.ReadTimeout("t")), ProviderTimeoutError),
        (raises(httpx.ConnectError("c")), ProviderUnavailableError),
        (lambda r: httpx.Response(200, json={"sin": "message"}), ProviderError),
    ],
)
def test_complete_maps_each_ollama_failure_to_its_cause(handler, error) -> None:
    with pytest.raises(error):
        asyncio.run(provider_with(handler).complete(REQUEST))


def test_missing_model_message_names_the_model_and_is_user_safe() -> None:
    handler = ollama_error(404, 'model "deepseek-r1:14b" not found')
    with pytest.raises(ModelNotAvailableError) as caught:
        asyncio.run(provider_with(handler).complete(REQUEST))
    assert "deepseek-r1:14b" in str(caught.value) and "11434" not in str(caught.value)


def test_http_error_keeps_status_and_truncated_detail_for_logs() -> None:
    handler = ollama_error(500, "x" * 1000)
    with pytest.raises(ProviderHTTPError) as caught:
        asyncio.run(provider_with(handler).complete(REQUEST))
    assert caught.value.status == 500 and len(caught.value.detail) == 300


def test_stream_maps_error_status_and_midstream_error() -> None:
    async def collect(handler) -> None:
        async for _ in provider_with(handler).stream(REQUEST):
            pass

    with pytest.raises(ModelNotAvailableError):
        asyncio.run(collect(ollama_error(404, 'model "x" not found')))
    midstream = '{"message":{"content":"ho"}}\n{"error":"model requires more system memory"}\n'
    with pytest.raises(ProviderResourceError):
        asyncio.run(collect(lambda r: httpx.Response(200, text=midstream)))


def test_thinking_block_is_removed_from_complete() -> None:
    content = "<think>\nPuesto: inventado\nrazono...\n</think>\n\nPuesto: Administrativo"
    handler = lambda r: httpx.Response(200, json={"message": {"content": content}})  # noqa: E731
    result = asyncio.run(provider_with(handler).complete(REQUEST))
    assert result.content == "Puesto: Administrativo"


def test_strip_thinking_handles_unclosed_block_and_plain_text() -> None:
    assert strip_thinking("<think>sin cerrar, cortado por num_predict") == ""
    assert strip_thinking("respuesta normal") == "respuesta normal"


# ------------------------------------------------------------------ traducción al usuario


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ModelNotAvailableError("El modelo no está descargado"), 422, "model_not_available"),
        (PolicyError("La entrada supera el límite permitido"), 422, "policy_rejected"),
        (ProviderTimeoutError("http://ollama:11434 timeout"), 504, "model_timeout"),
        (ProviderResourceError("http://ollama:11434 memory"), 503, "model_out_of_memory"),
        (ProviderUnavailableError("http://ollama:11434 down"), 503, "provider_unavailable"),
        (
            ProviderHTTPError("http://ollama:11434", status=500, detail="boom"),
            502,
            "provider_error",
        ),
        (ProviderError("http://ollama:11434 raro"), 502, "provider_error"),
        (RuntimeError("bug"), 500, "internal_error"),
    ],
)
def test_describe_error_gives_distinct_causes_without_internals(error, status, code) -> None:
    info = describe_error(error)
    assert (info.status, info.code) == (status, code)
    assert "11434" not in info.message and "http://" not in info.message and info.message


def test_timeout_message_suggests_what_to_do() -> None:
    message = describe_error(ProviderTimeoutError("t")).message
    assert "AI_TIMEOUT_SECONDS" in message and "más pequeño" in message


# ------------------------------------------------------------------ gateway: registro


def gateway_with(handler, retries: int = 0) -> Gateway:
    provider = provider_with(handler)
    return Gateway(
        {"ollama": provider},
        [Route("ollama", "deepseek-r1:14b")],
        GatewayPolicy(max_retries=retries, retry_backoff_seconds=0),
    )


def test_gateway_logs_failure_with_cause_model_and_latency(caplog) -> None:
    gateway = gateway_with(ollama_error(500, "model requires more system memory"))
    with (
        caplog.at_level(logging.INFO, logger="ai_gateway.gateway"),
        pytest.raises(ProviderResourceError),
    ):
        asyncio.run(gateway.complete(REQUEST))
    record = next(r for r in caplog.records if r.levelno == logging.WARNING)
    fields = record.fields
    assert fields["model"] == "deepseek-r1:14b" and fields["provider"] == "ollama"
    assert fields["error_kind"] == "ProviderResourceError" and "memory" in fields["detail"]
    assert fields["latency_ms"] >= 0


def test_gateway_logs_missing_model_and_success_without_prompt(caplog) -> None:
    gateway = gateway_with(ollama_error(404, 'model "deepseek-r1:14b" not found'))
    with (
        caplog.at_level(logging.INFO, logger="ai_gateway.gateway"),
        pytest.raises(ModelNotAvailableError),
    ):
        asyncio.run(gateway.complete(REQUEST))
    assert caplog.records[-1].fields["error_kind"] == "ModelNotAvailableError"

    caplog.clear()
    ok = gateway_with(lambda r: httpx.Response(200, json={"message": {"content": "hola"}}))
    secret_prompt = REQUEST.model_copy(
        update={"messages": [ChatMessage(role="user", content="PROMPT-SECRETO")]}
    )
    with caplog.at_level(logging.INFO, logger="ai_gateway.gateway"):
        asyncio.run(ok.complete(secret_prompt))
    record = caplog.records[-1]
    assert record.fields["status"] == "ok"
    assert "PROMPT-SECRETO" not in json.dumps(record.fields) + record.getMessage()


def test_gateway_retries_only_unavailability_and_bounded() -> None:
    calls = {"n": 0}

    def down(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("c")

    with pytest.raises(ProviderUnavailableError):
        asyncio.run(gateway_with(down, retries=1).complete(REQUEST))
    assert calls["n"] == 2  # un intento + un reintento

    calls["n"] = 0

    def slow(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("t")

    with pytest.raises(ProviderTimeoutError):
        asyncio.run(gateway_with(slow, retries=1).complete(REQUEST))
    assert calls["n"] == 1  # un timeout no se repite: doblaría la espera


# ------------------------------------------------------------------ chat con enlaces


def test_system_prompt_says_links_are_not_opened() -> None:
    """El chat no descarga enlaces: el modelo no debe inventar el contenido de una URL."""
    from products.personal_ai.prompts import build_system_prompt

    prompt = build_system_prompt()
    assert "no inventes ni supongas su contenido" in prompt
    assert (
        "No afirmes que lo has abierto salvo que una herramienta real lo haya consultado"
        in prompt
    )
