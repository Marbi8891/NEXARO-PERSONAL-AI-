import json
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ai_gateway.errors import (
    ModelNotAvailableError,
    ProviderError,
    ProviderHTTPError,
    ProviderResourceError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from ai_gateway.schemas import CompletionRequest, CompletionResult, InferenceMetrics, StreamChunk

DEFAULT_TIMEOUT_SECONDS = 180.0
# Descarga de modelos: puede durar mucho; solo se limita la espera ENTRE líneas de progreso.
PULL_IDLE_TIMEOUT_SECONDS = 300.0
HEALTH_TIMEOUT_SECONDS = 8.0
CONNECT_TIMEOUT_SECONDS = 5.0
_NS_PER_MS = 1_000_000


def _ms(nanoseconds: object) -> float | None:
    return round(nanoseconds / _NS_PER_MS, 1) if isinstance(nanoseconds, int) else None


def _pull_error(status: int, body: bytes) -> Exception:
    """Ollama informa de un modelo inexistente con un error de manifiesto («file does not
    exist», «not found»): eso es un error del usuario, apto para mostrarse; el resto no."""
    text = body.decode("utf-8", "replace").lower()
    if status == 404 or "not found" in text or "does not exist" in text or "manifest" in text:
        return ModelNotAvailableError(
            "Ese modelo no existe en la biblioteca de Ollama. Revisa el nombre y la etiqueta."
        )
    return ProviderError(f"Ollama rechazó la descarga ({status})")


_ERROR_DETAIL_MAX_CHARS = 300
_RESOURCE_MARKERS = ("memory", "killed", "insufficient", "resource")
# Modelos de razonamiento (deepseek-r1, qwq...) escriben su razonamiento entre <think> y </think>.
_THINK_RE = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL | re.IGNORECASE)


def _error_text(body: bytes) -> str:
    """Texto de error de Ollama (`{"error": "..."}`), recortado. Solo para logs."""
    raw = body.decode("utf-8", "replace")
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
            raw = parsed["error"]
    except ValueError:
        pass
    return raw.strip()[:_ERROR_DETAIL_MAX_CHARS]


def _status_error(status: int, body: bytes, model: str) -> Exception:
    """Traduce una respuesta de error de `/api/chat` a la causa real.

    Ollama responde 404 cuando el modelo no está descargado y 500 con un texto de memoria
    («model requires more system memory», proceso «killed») cuando no cabe en la RAM.
    """
    detail = _error_text(body)
    lowered = detail.lower()
    if status == 404 or ("model" in lowered and "not found" in lowered):
        return ModelNotAvailableError(
            f"El modelo «{model}» no está descargado en Ollama. Descárgalo en Modelos o elige otro."
        )
    if any(marker in lowered for marker in _RESOURCE_MARKERS):
        return ProviderResourceError(f"Ollama sin recursos para el modelo ({status}): {detail}")
    return ProviderHTTPError(f"Ollama respondió {status}: {detail}", status=status, detail=detail)


def strip_thinking(content: str) -> str:
    """Quita el bloque de razonamiento de los modelos de tipo «thinking». Si la respuesta queda
    vacía (el modelo solo razonó), se devuelve vacía: quien llama lo trata como respuesta vacía."""
    return _THINK_RE.sub("", content).strip() if "<think>" in content.lower() else content


class OllamaProvider:
    """Cliente de Ollama. Un único `httpx.AsyncClient` con conexiones persistentes durante toda la
    vida de la aplicación (se cierra con `aclose()`), en lugar de uno por petición."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        *,
        default_timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
        keep_alive: str | None = None,
        num_ctx: int | None = None,
        num_thread: int | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._default_timeout = default_timeout
        self._keep_alive = keep_alive
        self._num_ctx = num_ctx
        self._num_thread = num_thread
        self._http = httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(default_timeout, connect=CONNECT_TIMEOUT_SECONDS),
            limits=httpx.Limits(max_keepalive_connections=10, keepalive_expiry=300),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    def _payload(self, request: CompletionRequest, *, stream: bool) -> dict[str, Any]:
        options: dict[str, Any] = {}
        if request.max_output_tokens is not None:
            options["num_predict"] = request.max_output_tokens
        if request.temperature is not None:
            options["temperature"] = request.temperature
        # num_ctx constante entre peticiones: si cambia, Ollama recarga el modelo.
        if self._num_ctx is not None:
            options["num_ctx"] = self._num_ctx
        if self._num_thread is not None:
            options["num_thread"] = self._num_thread
        payload: dict[str, Any] = {
            "model": request.model,
            "messages": [m.model_dump() for m in request.messages],
            "stream": stream,
        }
        if options:
            payload["options"] = options
        if self._keep_alive is not None:
            payload["keep_alive"] = self._keep_alive
        return payload

    def _timeout(self, request: CompletionRequest) -> httpx.Timeout:
        return httpx.Timeout(
            request.timeout_seconds or self._default_timeout, connect=CONNECT_TIMEOUT_SECONDS
        )

    @staticmethod
    def _metrics(body: dict[str, Any], ttft_ms: float | None, total_ms: float) -> InferenceMetrics:
        return InferenceMetrics(
            ttft_ms=ttft_ms,
            load_ms=_ms(body.get("load_duration")),
            prompt_eval_ms=_ms(body.get("prompt_eval_duration")),
            generation_ms=_ms(body.get("eval_duration")),
            total_ms=round(total_ms, 1),
            prompt_tokens=body.get("prompt_eval_count"),
            prompt_cached_tokens=body.get("prompt_eval_cached_count"),
            tokens=body.get("eval_count"),
            done_reason=body.get("done_reason"),
        )

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        started = time.perf_counter()
        try:
            response = await self._http.post(
                f"{self._base_url}/api/chat",
                json=self._payload(request, stream=False),
                timeout=self._timeout(request),
            )
            if response.status_code >= 400:
                raise _status_error(response.status_code, response.content, request.model)
            body = response.json()
            content = strip_thinking(body["message"]["content"])
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc

        total_ms = (time.perf_counter() - started) * 1000
        return CompletionResult(
            content=content,
            model=request.model,
            provider=self.name,
            input_tokens=body.get("prompt_eval_count"),
            output_tokens=body.get("eval_count"),
            latency_ms=total_ms,
            metrics=self._metrics(body, None, total_ms),
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Streaming real (NDJSON de Ollama).

        Si el consumidor deja de iterar o se cancela, se cierra la conexión
        y Ollama detiene la generación.
        """
        started = time.perf_counter()
        ttft_ms: float | None = None
        try:
            async with self._http.stream(
                "POST",
                f"{self._base_url}/api/chat",
                json=self._payload(request, stream=True),
                timeout=self._timeout(request),
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise _status_error(response.status_code, body, request.model)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise _status_error(500, line.encode(), request.model)
                    content = chunk.get("message", {}).get("content") or ""
                    if content:
                        if ttft_ms is None:
                            ttft_ms = round((time.perf_counter() - started) * 1000, 1)
                        yield StreamChunk(content=content)
                    if chunk.get("done"):
                        total_ms = (time.perf_counter() - started) * 1000
                        yield StreamChunk(
                            done=True, metrics=self._metrics(chunk, ttft_ms, total_ms)
                        )
                        return
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc
        raise ProviderError("Ollama cerró la conexión sin terminar la respuesta")

    async def list_models(self) -> list[dict[str, Any]]:
        """Modelos instalados en Ollama (`/api/tags`): nombre, tamaño, parámetros y cuantización."""
        try:
            response = await self._http.get(
                f"{self._base_url}/api/tags", timeout=HEALTH_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            items = response.json()["models"]
            return [
                {
                    "name": str(item["name"]),
                    "size_bytes": item.get("size"),
                    "parameter_size": (item.get("details") or {}).get("parameter_size"),
                    "quantization": (item.get("details") or {}).get("quantization_level"),
                }
                for item in items
            ]
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (httpx.HTTPStatusError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc

    async def show_model(self, model: str) -> dict[str, Any]:
        """Lo que Ollama declara de un modelo instalado (`/api/show`): ventana de contexto,
        capacidades (`completion`, `tools`, `vision`, `embedding`...) y familia. None en lo que la
        versión de Ollama no informe."""
        try:
            response = await self._http.post(
                f"{self._base_url}/api/show", json={"model": model}, timeout=HEALTH_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            body = response.json()
            info = body.get("model_info") if isinstance(body.get("model_info"), dict) else {}
            details = body.get("details") if isinstance(body.get("details"), dict) else {}
            architecture = info.get("general.architecture")
            context = info.get(f"{architecture}.context_length") if architecture else None
            capabilities = body.get("capabilities")
            return {
                "context_length": context if isinstance(context, int) else None,
                "capabilities": (
                    [str(c) for c in capabilities] if isinstance(capabilities, list) else None
                ),
                "family": details.get("family"),
            }
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (httpx.HTTPStatusError, AttributeError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc

    async def loaded_models(self) -> list[dict[str, Any]]:
        """Modelos cargados ahora en memoria (`/api/ps`): tamaño en memoria, parte en GPU y hasta
        cuándo seguirán cargados. Lo informa Ollama; aquí no se estima nada."""
        try:
            response = await self._http.get(
                f"{self._base_url}/api/ps", timeout=HEALTH_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            items = response.json()["models"] or []
            return [
                {
                    "name": str(item["name"]),
                    "size_bytes": item.get("size"),
                    "vram_bytes": item.get("size_vram"),
                    "expires_at": item.get("expires_at"),
                    "parameter_size": (
                        item["details"].get("parameter_size")
                        if isinstance(item.get("details"), dict)
                        else None
                    ),
                }
                for item in items
            ]
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (httpx.HTTPStatusError, AttributeError, KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc

    async def pull_model(self, model: str) -> AsyncIterator[dict[str, Any]]:
        """Descarga un modelo (`/api/pull`) y emite su progreso: `status` y, al descargar,
        `total`/`completed` en bytes. Si el consumidor deja de iterar, se cierra la conexión.
        Un modelo inexistente o un error de Ollama lanza ModelNotAvailableError/ProviderError."""
        try:
            async with self._http.stream(
                "POST",
                f"{self._base_url}/api/pull",
                json={"model": model, "stream": True},
                timeout=httpx.Timeout(PULL_IDLE_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
            ) as response:
                if response.status_code >= 400:
                    body = await response.aread()
                    raise _pull_error(response.status_code, body)
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if "error" in item:
                        raise _pull_error(200, str(item["error"]).encode())
                    yield {
                        "status": str(item.get("status", "")),
                        "total": item.get("total"),
                        "completed": item.get("completed"),
                    }
                    if item.get("status") == "success":
                        return
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama dejó de informar del progreso") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        except (TypeError, ValueError) as exc:
            raise ProviderError("Respuesta no válida de Ollama") from exc
        raise ProviderError("Ollama cerró la descarga sin terminarla")

    async def delete_model(self, model: str) -> bool:
        """Borra un modelo instalado (`/api/delete`). False si no estaba instalado."""
        try:
            response = await self._http.request(
                "DELETE",
                f"{self._base_url}/api/delete",
                json={"model": model},
                timeout=HEALTH_TIMEOUT_SECONDS,
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise ProviderError(f"Ollama rechazó el borrado ({response.status_code})")
        return True

    async def embed(self, model: str, texts: list[str], timeout: float) -> list[list[float]]:
        """Vectores de `texts` con un modelo de embeddings local (`/api/embed`), en el mismo orden.
        404 = modelo no instalado (ModelNotAvailableError): quien llama vuelve a búsqueda léxica."""
        try:
            response = await self._http.post(
                f"{self._base_url}/api/embed",
                json={"model": model, "input": texts, "keep_alive": self._keep_alive or "5m"},
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError("Ollama agotó el tiempo de espera") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailableError("Ollama no está disponible") from exc
        if response.status_code >= 400:
            raise _status_error(response.status_code, response.content, model)
        try:
            vectors = response.json()["embeddings"]
            if not isinstance(vectors, list) or len(vectors) != len(texts):
                raise ValueError("número de vectores distinto del de textos")
            return [[float(x) for x in v] for v in vectors]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProviderError("Respuesta de embeddings no válida de Ollama") from exc

    async def health(self) -> bool:
        try:
            response = await self._http.get(
                f"{self._base_url}/api/tags", timeout=HEALTH_TIMEOUT_SECONDS
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return False
        return True
