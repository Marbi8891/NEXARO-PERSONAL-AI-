"""AI Gateway: único punto por el que los productos llaman a modelos.

Implementa el mismo contrato que un proveedor (`ChatProvider`), de modo que los casos de uso
no saben si hablan con un modelo local, con Bedrock o con una cadena de respaldo.
"""

import asyncio
import copy
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ai_gateway.breaker import CircuitBreaker
from ai_gateway.errors import (
    ModelNotAvailableError,
    PolicyError,
    ProviderError,
    ProviderUnavailableError,
)
from ai_gateway.policy import GatewayPolicy
from ai_gateway.providers.base import ChatProvider
from ai_gateway.schemas import CompletionRequest, CompletionResult, InferenceMetrics, StreamChunk
from ai_gateway.streaming import stream_completion
from ai_gateway.usage import ModelPrice, Status, UsageStore, estimate_cost

logger = logging.getLogger(__name__)


def _canonical_model(name: str) -> str:
    """Ollama guarda `modelo` como `modelo:latest`: ambos nombres son el mismo modelo."""
    return name if ":" in name else f"{name}:latest"


def model_installed(model: str, installed: list[dict[str, Any]]) -> bool:
    wanted = _canonical_model(model)
    return any(_canonical_model(str(m["name"])) == wanted for m in installed)


@dataclass(frozen=True)
class Route:
    provider: str
    model: str


class Gateway:
    def __init__(
        self,
        providers: Mapping[str, ChatProvider],
        routes: list[Route],
        policy: GatewayPolicy | None = None,
        *,
        cloud: frozenset[str] = frozenset(),
        prices: Mapping[tuple[str, str], ModelPrice] | None = None,
        usage: UsageStore | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        policy = policy or GatewayPolicy()
        if not routes:
            raise ValueError("El gateway necesita al menos una ruta")
        missing = {r.provider for r in routes} - providers.keys()
        if missing:
            raise ValueError(f"Rutas a proveedores no registrados: {sorted(missing)}")
        uses_cloud = any(r.provider in cloud for r in routes)
        if uses_cloud and not policy.allow_cloud:
            raise ValueError("Hay rutas en la nube pero la política no las permite")
        if uses_cloud and (policy.cloud_monthly_budget_usd is None or usage is None):
            raise ValueError("Las rutas en la nube exigen presupuesto mensual y registro de uso")

        self._providers = providers
        self._routes = routes
        self._policy = policy
        self._cloud = cloud
        self._prices = prices or {}
        self._usage = usage
        self._sleep = sleep
        self._breakers = {
            name: CircuitBreaker(policy.breaker_threshold, policy.breaker_cooldown_seconds, clock)
            for name in providers
        }
        self._capabilities_cache: tuple[float, dict[str, Any]] | None = None
        self._capabilities_lock = asyncio.Lock()
        self._capabilities_ttl_seconds = 30.0

    @property
    def name(self) -> str:
        return self._routes[0].provider

    @property
    def model(self) -> str:
        return self._routes[0].model

    async def health(self) -> bool:
        return await self._providers[self.name].health()

    async def readiness(self) -> tuple[bool, bool | None]:
        """(proveedor principal disponible, modelo configurado instalado).

        Con un proveedor que lista modelos basta una sola llamada: si responde, está disponible.
        `None` = el proveedor no sabe decir qué modelos tiene (p. ej. Bedrock).
        """
        provider = self._providers[self.name]
        lister = getattr(provider, "list_models", None)
        if lister is None:
            return await provider.health(), None
        try:
            installed = await lister()
        except ProviderError:
            return False, None
        return True, model_installed(self.model, installed)

    async def available_models(self) -> dict[str, Any]:
        """Lo que un usuario puede elegir: proveedor principal, modelo por defecto y, si el
        proveedor sabe listarlos, los modelos instalados. Sin URLs ni detalles internos."""
        provider = self._providers[self.name]
        lister = getattr(provider, "list_models", None)
        models: list[dict[str, Any]] = []
        available = True
        if lister is not None:
            try:
                models = await lister()
            except ProviderError:
                available = False
        else:
            available = await provider.health()
        return {
            "provider": self.name,
            # Para agrupar el selector en Local / Nube sin deducirlo del nombre del proveedor.
            "cloud": self.name in self._cloud,
            "default_model": self.model,
            "selectable": lister is not None,
            "available": available,
            "default_installed": (
                model_installed(self.model, models) if lister is not None and available else None
            ),
            "fallback": [r.provider for r in self._routes[1:]],
            "models": models,
        }

    async def _routes_for(self, request: CompletionRequest) -> list[Route]:
        """Rutas de esta petición. Sin modelo elegido: la cadena configurada (con respaldo).
        Con modelo elegido: solo el proveedor principal con ese modelo, comprobado antes."""
        model = request.model_override
        if model is not None:
            provider = self._providers[self.name]
            lister = getattr(provider, "list_models", None)
            if lister is None:
                raise ModelNotAvailableError("El proveedor configurado no permite elegir modelo")
            installed = await lister()  # ProviderError si el proveedor está caído
            if not model_installed(model, installed):
                raise ModelNotAvailableError(
                    f"El modelo «{model}» no está instalado. Elige otro o vuelve a «Automático»."
                )
            return [Route(self.name, model)]

        candidates = request.model_candidates
        if candidates:
            provider = self._providers[self.name]
            lister = getattr(provider, "list_models", None)
            if lister is None:
                return self._routes
            installed = await lister()
            selected = [name for name in candidates if model_installed(name, installed)]
            candidate_routes = [Route(self.name, name) for name in selected]
            # Si el modelo desapareció entre la clasificación y la ejecución, se conserva
            # la cadena configurada. También permite respaldos en otros proveedores.
            if candidate_routes:
                candidate_routes.extend(
                    route for route in self._routes if route not in candidate_routes
                )
                return candidate_routes
        return self._routes

    def protected_models(self) -> set[str]:
        """Modelos de las rutas configuradas: no se pueden borrar desde la aplicación."""
        return {_canonical_model(r.model) for r in self._routes}

    def _manager(self, method: str) -> Any:
        """El proveedor principal, si sabe gestionar modelos (hoy, solo Ollama)."""
        handler = getattr(self._providers[self.name], method, None)
        if handler is None:
            raise ModelNotAvailableError("El proveedor configurado no permite gestionar modelos")
        return handler

    async def model_details(self, names: list[str]) -> dict[str, dict[str, Any] | None] | None:
        """Detalles declarados (contexto, capacidades) de modelos del proveedor principal, en
        paralelo. None si el proveedor no sabe darlos; None por modelo si ese falla."""
        handler = getattr(self._providers[self.name], "show_model", None)
        if handler is None:
            return None

        async def one(name: str) -> dict[str, Any] | None:
            try:
                details: dict[str, Any] = await handler(name)
            except ProviderError:
                return None
            return details

        results = await asyncio.gather(*(one(n) for n in names))
        return dict(zip(names, results, strict=True))

    async def loaded_models(self) -> list[dict[str, Any]] | None:
        """Modelos cargados en memoria en el proveedor principal. None si no sabe decirlo (p. ej.
        Bedrock); ProviderError si sabe pero no responde."""
        handler = getattr(self._providers[self.name], "loaded_models", None)
        if handler is None:
            return None
        models: list[dict[str, Any]] = await handler()
        return models

    async def model_capabilities(self, *, refresh: bool = False) -> dict[str, Any]:
        """Inventario combinado de modelos y capacidades declaradas por el proveedor.

        Cache TTL de 30 s para evitar /api/tags, /api/show y /api/ps en cada petición.
        Los campos no declarados por el proveedor permanecen en None.
        """
        async with self._capabilities_lock:
            now = time.monotonic()
            cached = self._capabilities_cache
            if not refresh and cached is not None and cached[0] > now:
                return copy.deepcopy(cached[1])

            inventory = await self.available_models()
            installed = inventory.get("models", []) if inventory.get("available") else []
            names = [str(item["name"]) for item in installed if item.get("name")]
            details = await self.model_details(names) if names else {}
            try:
                loaded = await self.loaded_models()
            except ProviderError:
                loaded = None
            loaded_by_name = {
                _canonical_model(str(item["name"])): item
                for item in (loaded or [])
                if item.get("name")
            }

            models: list[dict[str, Any]] = []
            for item in installed:
                name = str(item["name"])
                declared = (details or {}).get(name)
                active = loaded_by_name.get(_canonical_model(name))
                models.append(
                    {
                        **item,
                        "context_length": declared.get("context_length") if declared else None,
                        "capabilities": declared.get("capabilities") if declared else None,
                        "family": declared.get("family") if declared else None,
                        "loaded": active is not None if loaded is not None else None,
                        "vram_bytes": active.get("vram_bytes") if active else None,
                        "expires_at": active.get("expires_at") if active else None,
                    }
                )

            result = {
                "provider": inventory["provider"],
                "available": inventory["available"],
                "selectable": inventory["selectable"],
                "default_model": inventory["default_model"],
                "default_installed": inventory["default_installed"],
                "fallback": inventory["fallback"],
                "loaded_available": loaded is not None,
                "details_available": details is not None,
                "models": models,
            }
            self._capabilities_cache = (now + self._capabilities_ttl_seconds, result)
            return copy.deepcopy(result)

    def invalidate_model_capabilities(self) -> None:
        """Invalida el inventario tras cambios de modelos o una actualización explícita."""
        self._capabilities_cache = None

    def pull_model(self, model: str) -> AsyncIterator[dict[str, Any]]:
        stream: AsyncIterator[dict[str, Any]] = self._manager("pull_model")(model)
        self.invalidate_model_capabilities()

        async def tracked() -> AsyncIterator[dict[str, Any]]:
            async for item in stream:
                yield item
                if item.get("status") == "success":
                    self.invalidate_model_capabilities()

        return tracked()

    async def delete_model(self, model: str) -> bool:
        if _canonical_model(model) in self.protected_models():
            raise PolicyError("Ese modelo lo usa la configuración: cámbiala antes de borrarlo")
        deleted: bool = await self._manager("delete_model")(model)
        if deleted:
            self.invalidate_model_capabilities()
        return deleted

    async def aclose(self) -> None:
        """Cierra los clientes HTTP de los proveedores que los mantienen abiertos."""
        for provider in self._providers.values():
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()

    async def describe(self) -> list[dict[str, Any]]:
        """Estado de cada ruta para administración: salud, cortacircuitos y modelos instalados."""
        rows: list[dict[str, Any]] = []
        for route in self._routes:
            provider = self._providers[route.provider]
            breaker = self._breakers[route.provider]
            try:
                healthy = await provider.health()
            except Exception:  # un proveedor roto no debe tumbar el panel
                healthy = False
            installed: list[dict[str, Any]] | None = None
            lister = getattr(provider, "list_models", None)
            if lister is not None and healthy:
                try:
                    installed = await lister()
                except ProviderError:
                    installed = None
            rows.append(
                {
                    "provider": route.provider,
                    "model": route.model,
                    "cloud": route.provider in self._cloud,
                    "healthy": healthy,
                    "circuit": breaker.state,
                    "consecutive_failures": breaker.failures,
                    "installed_models": installed,
                    "model_installed": (
                        None if installed is None else model_installed(route.model, installed)
                    ),
                }
            )
        return rows

    def _check_input(self, request: CompletionRequest) -> None:
        chars = sum(len(m.content) for m in request.messages)
        if chars > self._policy.max_input_chars:
            raise PolicyError("La entrada supera el límite permitido")

    def _routed(self, route: Route, request: CompletionRequest) -> CompletionRequest:
        policy = self._policy
        return request.model_copy(
            update={
                "model": route.model,
                "max_output_tokens": min(
                    request.max_output_tokens or policy.max_output_tokens,
                    policy.max_output_tokens,
                ),
                "timeout_seconds": request.timeout_seconds or policy.timeout_seconds,
            }
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Como `complete`, pero entregando fragmentos. Reintentos y rutas de respaldo solo valen
        mientras no se haya emitido contenido: una vez empezada la respuesta, un fallo se propaga.
        El uso se registra al terminar, fallar o cancelarse (cancelado = `ok` con error_kind)."""
        self._check_input(request)
        last_error: ProviderError | None = None
        for route in await self._routes_for(request):
            denial = await self._denial(route)
            if denial is not None:
                await self._record(request, route, "denied", error_kind=denial)
                if denial == "circuit_open" and last_error is None:
                    last_error = ProviderUnavailableError("Proveedor en pausa tras varios fallos")
                continue
            routed = self._routed(route, request)
            provider = self._providers[route.provider]
            breaker = self._breakers[route.provider]
            for attempt in range(self._policy.max_retries + 1):
                if attempt > 0 and not breaker.allow():
                    break  # el fallo anterior abrió el circuito: no se reintenta
                started = time.perf_counter()
                emitted = False
                final: InferenceMetrics | None = None
                try:
                    async for chunk in stream_completion(provider, routed):
                        if chunk.done:
                            final = chunk.metrics
                        else:
                            emitted = True
                        yield chunk
                except ProviderError as exc:
                    latency = (time.perf_counter() - started) * 1000
                    if isinstance(exc, ProviderUnavailableError):
                        breaker.failure()
                    await self._record(
                        request,
                        route,
                        "error",
                        latency_ms=latency,
                        error_kind=type(exc).__name__,
                        error=exc,
                    )
                    if emitted:
                        raise
                    last_error = exc
                    if (
                        isinstance(exc, ProviderUnavailableError)
                        and attempt < self._policy.max_retries
                        and breaker.state != "open"
                    ):
                        await self._sleep(self._policy.retry_backoff_seconds * 2**attempt)
                        continue
                    break
                except ModelNotAvailableError as exc:
                    await self._record(
                        request,
                        route,
                        "error",
                        latency_ms=(time.perf_counter() - started) * 1000,
                        error_kind=type(exc).__name__,
                        error=exc,
                    )
                    raise
                except (asyncio.CancelledError, GeneratorExit):
                    # El cliente se fue o pulsó Detener: la generación parcial también costó tiempo.
                    await asyncio.shield(
                        self._record_stream(request, route, started, final, "cancelled")
                    )
                    raise
                else:
                    breaker.success()
                    await self._record_stream(request, route, started, final, None)
                    return
        if last_error is not None:
            raise last_error
        raise PolicyError("Ningún proveedor permitido por la política")

    async def _record_stream(
        self,
        request: CompletionRequest,
        route: Route,
        started: float,
        metrics: InferenceMetrics | None,
        error_kind: str | None,
    ) -> None:
        latency = (time.perf_counter() - started) * 1000
        result = CompletionResult(
            content="",
            model=route.model,
            provider=route.provider,
            input_tokens=metrics.prompt_tokens if metrics else None,
            output_tokens=metrics.tokens if metrics else None,
            latency_ms=metrics.total_ms if metrics and metrics.total_ms else latency,
            metrics=metrics,
        )
        await self._record(request, route, "ok", result=result, error_kind=error_kind)

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        chars = sum(len(m.content) for m in request.messages)
        if chars > self._policy.max_input_chars:
            raise PolicyError("La entrada supera el límite permitido")

        last_error: ProviderError | None = None
        for route in await self._routes_for(request):
            denial = await self._denial(route)
            if denial is not None:
                await self._record(request, route, "denied", error_kind=denial)
                if denial == "circuit_open" and last_error is None:
                    last_error = ProviderUnavailableError("Proveedor en pausa tras varios fallos")
                continue
            try:
                return await self._attempt(route, request)
            except ProviderError as exc:
                last_error = exc  # se prueba la siguiente ruta (si la hay y está permitida)

        if last_error is not None:
            raise last_error
        raise PolicyError("Ningún proveedor permitido por la política")

    async def _denial(self, route: Route) -> str | None:
        if route.provider in self._cloud:
            if not self._policy.allow_cloud:
                return "cloud_disabled"
            budget = self._policy.cloud_monthly_budget_usd
            if budget is not None and self._usage is not None:
                spent = await asyncio.to_thread(self._usage.month_cost_usd)
                if spent >= budget:
                    return "budget_exceeded"
        # Lo último: `allow()` gasta la sonda de un circuito semiabierto, y no debe gastarse
        # en una petición que la política o el presupuesto ya han rechazado.
        if not self._breakers[route.provider].allow():
            return "circuit_open"
        return None

    async def _attempt(self, route: Route, request: CompletionRequest) -> CompletionResult:
        policy = self._policy
        routed = self._routed(route, request)
        provider = self._providers[route.provider]
        started = time.perf_counter()
        error: ProviderError | None = None

        breaker = self._breakers[route.provider]
        for attempt in range(policy.max_retries + 1):
            if attempt > 0 and not breaker.allow():
                break  # el fallo anterior abrió el circuito: no se vuelve a llamar al proveedor
            try:
                result = await provider.complete(routed)
            except ProviderUnavailableError as exc:
                error = exc
                breaker.failure()
                if attempt < policy.max_retries and breaker.state != "open":
                    await self._sleep(policy.retry_backoff_seconds * 2**attempt)
                    continue
            except ModelNotAvailableError as exc:
                # El proveedor responde (el modelo no está descargado): no cuenta como fallo.
                await self._record(
                    request,
                    route,
                    "error",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_kind=type(exc).__name__,
                    error=exc,
                )
                raise
            except ProviderError as exc:
                error = exc
            else:
                self._breakers[route.provider].success()
                await self._record(request, route, "ok", result=result)
                return result
            break

        assert error is not None
        latency = (time.perf_counter() - started) * 1000
        await self._record(
            request,
            route,
            "error",
            latency_ms=latency,
            error_kind=type(error).__name__,
            error=error,
        )
        raise error

    @staticmethod
    def _log(
        request: CompletionRequest,
        route: Route,
        status: Status,
        result: CompletionResult | None,
        latency_ms: float | None,
        error_kind: str | None,
        error: Exception | None,
    ) -> None:
        """Una línea por intento: proveedor, modelo, resultado y latencia. Nunca el prompt."""
        fields: dict[str, Any] = {
            "provider": route.provider,
            "model": route.model,
            "status": status,
            "experience": request.experience,
            "latency_ms": round(result.latency_ms if result else latency_ms or 0, 1),
        }
        if error_kind:
            fields["error_kind"] = error_kind
        if request.router_task is not None:
            fields["router_task"] = request.router_task
            fields["router_complexity"] = request.router_complexity
            fields["router_reason"] = request.router_reason
            candidates = request.model_candidates or []
            selected = next(
                (
                    index
                    for index, candidate in enumerate(candidates)
                    if _canonical_model(candidate) == _canonical_model(route.model)
                ),
                None,
            )
            fields["router_candidate_count"] = len(candidates)
            fields["router_candidate_rank"] = selected + 1 if selected is not None else None
            fields["router_fallback"] = selected != 0
        if error is not None:
            fields["detail"] = str(error)[:300]
            http_status = getattr(error, "status", None)
            if isinstance(http_status, int):
                fields["provider_status"] = http_status
        if result is not None and result.metrics is not None:
            fields["load_ms"] = result.metrics.load_ms
            fields["output_tokens"] = result.output_tokens
        level = logging.WARNING if status == "error" else logging.INFO
        logger.log(
            level,
            "ai %s provider=%s model=%s %s",
            status,
            route.provider,
            route.model,
            error_kind or "",
            extra={"fields": fields},
        )

    def _cost(self, route: Route, result: CompletionResult | None) -> float | None:
        if route.provider not in self._cloud:
            return 0.0
        price = self._prices.get((route.provider, route.model))
        if price is None or result is None:
            return None
        return estimate_cost(price, result.input_tokens, result.output_tokens)

    async def _record(
        self,
        request: CompletionRequest,
        route: Route,
        status: Status,
        *,
        result: CompletionResult | None = None,
        latency_ms: float | None = None,
        error_kind: str | None = None,
        error: Exception | None = None,
    ) -> None:
        self._log(request, route, status, result, latency_ms, error_kind, error)
        if self._usage is None:
            return
        try:
            await asyncio.to_thread(
                self._usage.record,
                user_id=request.user_id,
                organization_id=request.organization_id,
                api_key_id=request.api_key_id,
                experience=request.experience,
                agent=request.agent,
                project_id=request.project_id,
                provider=route.provider,
                model=route.model,
                status=status,
                input_tokens=result.input_tokens if result else None,
                output_tokens=result.output_tokens if result else None,
                latency_ms=result.latency_ms if result else latency_ms,
                metrics=result.metrics if result else None,
                cost_usd=self._cost(route, result) if status == "ok" else None,
                error_kind=error_kind,
            )
        except Exception:  # el registro de uso nunca debe tumbar una respuesta ya obtenida
            logger.exception("No se pudo registrar el uso del modelo")
