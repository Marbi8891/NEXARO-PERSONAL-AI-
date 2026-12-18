"""Cliente de Colibrì (`coli serve`, API compatible con OpenAI). ADR-0061.

Verificado contra el servidor de Colibrì 2.4.0 (`c/openai_server.py`): un modelo por proceso,
`GET /health`, `GET /v1/models[/{id}]`, `POST /v1/chat/completions` con JSON o SSE y errores
`{"error": {"message", "type", "param", "code"}}`. Solo se usan esos endpoints y los parámetros
que el servidor acepta (`max_tokens`, `temperature`, `stream`, `stream_options`).

Colibrì no gestiona modelos por HTTP (los instala `coli`): este proveedor no implementa
`pull_model`, `delete_model` ni `embed`, así el Gateway responde «no permite gestionar modelos».
"""

import json
import time
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx

from ai_gateway.errors import (
    ModelNotAvailableError,
    ProviderError,
    ProviderHTTPError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai_gateway.schemas import CompletionRequest, CompletionResult, InferenceMetrics, StreamChunk

DEFAULT_TIMEOUT_SECONDS = 180.0
HEALTH_TIMEOUT_SECONDS = 8.0
CONNECT_TIMEOUT_SECONDS = 5.0
_ERROR_DETAIL_MAX_CHARS = 300
# Saturación o reinicio del motor: transitorio, cuenta como indisponibilidad (reintento y
# cortacircuitos del Gateway). 429 = cola llena o agotada; 503 = motor reiniciándose.
_UNAVAILABLE_STATUSES = frozenset({429, 502, 503, 504})


def _error_fields(body: bytes) -> tuple[str | None, str]:
    """(code, mensaje) del cuerpo de error de Colibrì. Mensaje recortado: solo para logs."""
    raw = body.decode("utf-8", "replace")
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None, raw.strip()[:_ERROR_DETAIL_MAX_CHARS]
    error = parsed.get("error") if isinstance(parsed, dict) else None
    if isinstance(error, dict):
        code = error.get("code")
        message = error.get("message")
        return (
            code if isinstance(code, str) else None,
            message.strip()[:_ERROR_DETAIL_MAX_CHARS] if isinstance(message, str) else "",
        )
    return None, raw.strip()[:_ERROR_DETAIL_MAX_CHARS]


def _status_error(status: int, body: bytes, model: str) -> ProviderError | ModelNotAvailableError:
    code, detail = _error_fields(body)
    if code == "model_not_found":
        return ModelNotAvailableError(
            f"El modelo «{model}» no es el que sirve Colibrì. Elige otro o vuelve a «Automático»."
        )
    if status in _UNAVAILABLE_STATUSES:
        return ProviderUnavailableError(f"Colibrì no puede atender ahora ({status}, {code})")
    return ProviderHTTPError(
        f"Colibrì respondió {status} ({code}): {detail}", status=status, detail=detail
    )


class ColibriProvider:
    """Un único `httpx.AsyncClient` para toda la vida de la aplicación (se cierra con `aclose()`).
    No sigue redirecciones: la URL validada en Settings es el único destino posible."""

    name = "colibri"

    def __init__(
        self,
        base_url: str,
        *,
        api_key: str | None = None,
        default_timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._default_timeout = default_timeout
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.AsyncClient(
            transport=transport,
            headers=headers,
            follow_redirects=False,
            timeout=httpx.Timeout(default_timeout, connect=CONNECT_TIMEOUT_SECONDS),
            limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=300),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _timeout(self, request: CompletionRequest) -> httpx.Timeout:
        return httpx.Timeout(
            request.timeout_seconds or self._default_timeout, connect=CONNECT_TIMEOUT_SECONDS
        )

    @staticmethod
    def _payload(request: CompletionRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "stream": stream,
        }
        if request.max_output_tokens is not None:
            payload["max_tokens"] = request.max_output_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if stream:
            # Sin esto Colibrì no envía el recuento de tokens en streaming.
            payload["stream_options"] = {"include_usage": True}
        return payload

    @staticmethod
    def _usage(body: object) -> tuple[int | None, int | None]:
        if not isinstance(body, dict):
            return None, None
        prompt = body.get("prompt_tokens")
        completion = body.get("completion_tokens")
        return (
            prompt if isinstance(prompt, int) else None,
            completion if isinstance(completion, int) else None,
        )

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        started = time.perf_counter()
        try:
            response = await self._http.post(
                f"{self._base_url}/v1/chat/completions",
                json=self._payload(request, stream=False),
                timeout=self._timeout(request),
            )
            if not response.is_success:  # 3xx incluido: no se siguen redirecciones
                raise _status_error(response.status_code, response.content, request.model)
            body = response.json()
            choice = body["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("content no es texto")
            finish_reason = choice.get("finish_reason")
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Colibrì agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Colibrì no está disponible") from exc
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("Respuesta no válida de Colibrì") from exc

        total_ms = round((time.perf_counter() - started) * 1000, 1)
        prompt_tokens, tokens = self._usage(body.get("usage"))
        return CompletionResult(
            content=content,
            model=request.model,
            provider=self.name,
            input_tokens=prompt_tokens,
            output_tokens=tokens,
            latency_ms=total_ms,
            metrics=InferenceMetrics(
                total_ms=total_ms,
                prompt_tokens=prompt_tokens,
                tokens=tokens,
                done_reason=finish_reason if isinstance(finish_reason, str) else None,
            ),
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Streaming real (SSE). Solo se emite `delta.content`: el razonamiento
        (`delta.reasoning_content`) no llega al usuario, como `strip_thinking` en Ollama.

        Si el consumidor deja de iterar o se cancela, se cierra la conexión y Colibrì cancela la
        generación. Un stream que termina sin `[DONE]` es una respuesta incompleta (Colibrì
        cierra sin más si falla después de enviar el 200).
        """
        started = time.perf_counter()
        ttft_ms: float | None = None
        finish_reason: str | None = None
        prompt_tokens: int | None = None
        tokens: int | None = None
        try:
            async with self._http.stream(
                "POST",
                f"{self._base_url}/v1/chat/completions",
                json=self._payload(request, stream=True),
                timeout=self._timeout(request),
            ) as response:
                if not response.is_success:
                    body = await response.aread()
                    raise _status_error(response.status_code, body, request.model)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue  # línea vacía, comentario SSE (keepalive) o `event:`
                    data = line[5:].strip()
                    if data == "[DONE]":
                        total_ms = (time.perf_counter() - started) * 1000
                        yield StreamChunk(
                            done=True,
                            metrics=InferenceMetrics(
                                ttft_ms=ttft_ms,
                                # Medido por NEXARO: del primer fragmento al final. Colibrì no
                                # informa del tiempo de generación.
                                generation_ms=(
                                    round(total_ms - ttft_ms, 1) if ttft_ms is not None else None
                                ),
                                total_ms=round(total_ms, 1),
                                prompt_tokens=prompt_tokens,
                                tokens=tokens,
                                done_reason=finish_reason,
                            ),
                        )
                        return
                    chunk = json.loads(data)
                    if not isinstance(chunk, dict):
                        raise TypeError("fragmento SSE no es un objeto")
                    if "error" in chunk:
                        raise _status_error(500, data.encode(), request.model)
                    if chunk.get("usage") is not None:
                        prompt_tokens, tokens = self._usage(chunk["usage"])
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            if ttft_ms is None:
                                ttft_ms = round((time.perf_counter() - started) * 1000, 1)
                            yield StreamChunk(content=content)
                        if isinstance(choice.get("finish_reason"), str):
                            finish_reason = choice["finish_reason"]
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Colibrì agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Colibrì no está disponible") from exc
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("Respuesta no válida de Colibrì") from exc
        raise ProviderError("Colibrì cerró la conexión sin terminar la respuesta")

    async def _models(self) -> list[dict[str, Any]]:
        """`data` de `GET /v1/models`, tal cual. Colibrì sirve un único modelo por proceso."""
        try:
            response = await self._http.get(
                f"{self._base_url}/v1/models", timeout=HEALTH_TIMEOUT_SECONDS
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Colibrì agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Colibrì no está disponible") from exc
        if not response.is_success:
            code, detail = _error_fields(response.content)
            raise ProviderHTTPError(
                f"Colibrì respondió {response.status_code} ({code}) al listar modelos",
                status=response.status_code,
                detail=detail,
            )
        try:
            items = response.json()["data"]
            if not isinstance(items, list):
                raise TypeError("data no es una lista")
            return [item for item in items if isinstance(item, dict) and item.get("id")]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Colibrì") from exc

    async def list_models(self) -> list[dict[str, Any]]:
        """Modelos servidos, con las mismas claves que Ollama. Colibrì no informa de tamaño,
        parámetros ni cuantización: van como None (no se estiman)."""
        return [
            {
                "name": str(item["id"]),
                "size_bytes": None,
                "parameter_size": None,
                "quantization": None,
            }
            for item in await self._models()
        ]

    async def show_model(self, model: str) -> dict[str, Any]:
        """Lo que Colibrì declara del modelo (`GET /v1/models/{id}`): contexto que sostiene el
        motor y sus capacidades con las etiquetas de Colibrì (`chat`, `systemone`...)."""
        try:
            response = await self._http.get(
                f"{self._base_url}/v1/models/{quote(model, safe='')}",
                timeout=HEALTH_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise TypeError("el modelo no es un objeto")
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Colibrì agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Colibrì no está disponible") from exc
        except (httpx.HTTPStatusError, TypeError, ValueError) as exc:
            # ProviderError (no ModelNotAvailableError): el Gateway lo trata como «sin datos».
            raise ProviderError("Colibrì no informó del modelo") from exc
        context = body.get("context_length")
        capabilities = body.get("capabilities")
        return {
            "context_length": context if isinstance(context, int) else None,
            "capabilities": (
                [str(c) for c in capabilities] if isinstance(capabilities, list) else None
            ),
            "family": None,
        }

    async def loaded_models(self) -> list[dict[str, Any]]:
        """Colibrì mantiene su único modelo cargado mientras el motor vive: con `/health` en «ok»
        el modelo servido está cargado; reiniciándose (503), ninguno. Sin datos de memoria."""
        try:
            response = await self._http.get(
                f"{self._base_url}/health", timeout=HEALTH_TIMEOUT_SECONDS
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Colibrì agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Colibrì no está disponible") from exc
        if response.status_code == 503:
            return []
        if response.status_code >= 400:
            raise ProviderError(f"Colibrì respondió {response.status_code} a /health")
        return [
            {
                "name": str(item["id"]),
                "size_bytes": None,
                "vram_bytes": None,
                "expires_at": None,
                "parameter_size": None,
            }
            for item in await self._models()
        ]

    async def health(self) -> bool:
        """`/health` responde 200 `{"status": "ok"}` solo con el motor vivo y admitiendo."""
        try:
            response = await self._http.get(
                f"{self._base_url}/health", timeout=HEALTH_TIMEOUT_SECONDS
            )
            if response.status_code != 200:
                return False
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return False
        return isinstance(body, dict) and body.get("status") == "ok"
