"""AI Gateway: único punto por el que los productos llaman a modelos.

Implementa el mismo contrato que un proveedor (`ChatProvider`), de modo que los casos de uso
no saben si hablan con un modelo local, con Bedrock o con una cadena de respaldo.
"""

import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ai_gateway.breaker import BreakerFactory, CircuitBreaker, CircuitBreakerProtocol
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


class BudgetDeniedError(PolicyError):
    """La petición cloud no se pudo reservar dentro del presupuesto mensual."""


class Gateway:
    def __init__(
        self,
        providers: Mapping[str, ChatProvider],
        routes: list[Route],
        policy: GatewayPolicy | None = None,
        *,
        cloud: frozenset[str] = frozenset(),
        prices: Mapping[tuple[str, str], ModelPrice] | None = None,
        max_request_costs: Mapping[str, float] | None = None,
        usage: UsageStore | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        breaker_factory: BreakerFactory = CircuitBreaker,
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
        self._max_request_costs = max_request_costs or {}
        self._usage = usage
        self._sleep = sleep
        self._breakers: dict[str, CircuitBreakerProtocol] = {
            name: breaker_factory(policy.breaker_threshold, policy.breaker_cooldown_seconds, clock)
            for name in providers
        }
        # Cortacircuitos por modelo, solo para peticiones del router (ADR-0049): un modelo que
        # falla una y otra vez (tiempo agotado, error del proveedor, respuesta vacía) deja de
        # elegirse durante el cooldown sin pausar el proveedor entero.
        self._breaker_factory = breaker_factory
        self._clock = clock
        self._model_breakers: dict[str, CircuitBreakerProtocol] = {}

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
        if model is None:
            return self._routes
        provider = self._providers[self.name]
        lister = getattr(provider, "list_models", None)
        if lister is None:
            raise ModelNotAvailableError("El proveedor configurado no permite elegir modelo")
        installed = await lister()  # ProviderError si el proveedor está caído
        routes: list[Route] = []
        seen: set[str] = set()
        for name in [model, *(request.model_fallbacks or [])]:
            key = _canonical_model(name)
            if key not in seen and model_installed(name, installed):
                seen.add(key)
                routes.append(Route(self.name, name))
        if not routes:
            raise ModelNotAvailableError(
                f"El modelo «{model}» no está instalado. Elige otro o vuelve a «Automático»."
            )
        return routes

    def _model_breaker(
        self, request: CompletionRequest, route: Route
    ) -> CircuitBreakerProtocol | None:
        if request.model_fallbacks is None:
            return None  # elección explícita: el usuario decide, no se pausa su modelo
        key = _canonical_model(route.model)
        breaker = self._model_breakers.get(key)
        if breaker is None:
            policy = self._policy
            breaker = self._breaker_factory(
                policy.breaker_threshold, policy.breaker_cooldown_seconds, self._clock
            )
            self._model_breakers[key] = breaker
        return breaker

    def paused_models(self) -> list[str]:
        """Modelos con su cortacircuitos abierto: el router no los elige hasta el cooldown."""
        return [name for name, breaker in self._model_breakers.items() if breaker.state == "open"]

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

    def pull_model(self, model: str) -> AsyncIterator[dict[str, Any]]:
        stream: AsyncIterator[dict[str, Any]] = self._manager("pull_model")(model)
        return stream

    async def delete_model(self, model: str) -> bool:
        if _canonical_model(model) in self.protected_models():
            raise PolicyError("Ese modelo lo usa la configuración: cámbiala antes de borrarlo")
        deleted: bool = await self._manager("delete_model")(model)
        return deleted

    async def embed(self, model: str, texts: list[str], *, timeout: float) -> list[list[float]]:
        """Embeddings en el proveedor principal (ADR-0058). Solo proveedores locales los
        implementan (hoy Ollama): con uno de nube no hay `embed` y se lanza ModelNotAvailableError,
        así el texto de los documentos nunca sale de la máquina por esta vía."""
        vectors: list[list[float]] = await self._manager("embed")(model, texts, timeout)
        return vectors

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
        El uso se registra al terminar, fallar o cancelarse (cancelado = `ok` con error_kind).
        Con respaldo del router, un modelo que falla o termina sin respuesta deja paso al
        siguiente; el fragmento final dice qué modelo respondió (`metrics.model`)."""
        self._check_input(request)
        last_error: ProviderError | None = None
        routes = await self._routes_for(request)
        for index, route in enumerate(routes):
            model_breaker = self._model_breaker(request, route)
            # Primero la consulta sin efectos: no se gasta la sonda del proveedor en un modelo
            # en pausa.
            if model_breaker is not None and model_breaker.state == "open":
                await self._record(request, route, "denied", error_kind="model_circuit_open")
                if last_error is None:
                    last_error = ProviderUnavailableError("Modelo en pausa tras varios fallos")
                continue
            denial = await self._denial(route)
            if denial is not None:
                await self._record(request, route, "denied", error_kind=denial)
                if denial == "circuit_open" and last_error is None:
                    last_error = ProviderUnavailableError("Proveedor en pausa tras varios fallos")
                continue
            if model_breaker is not None and not model_breaker.allow():
                # Otra petición se llevó la única sonda del modelo entre la consulta y aquí.
                self._breakers[route.provider].abandon_probe()
                if last_error is None:
                    last_error = ProviderUnavailableError("Modelo en pausa tras varios fallos")
                continue
            routed = self._routed(route, request)
            provider = self._providers[route.provider]
            breaker = self._breakers[route.provider]
            for attempt in range(self._policy.max_retries + 1):
                if attempt > 0 and not breaker.allow():
                    break  # el fallo anterior abrió el circuito: no se reintenta
                reservation_id, reserved_cost, budget_denial = await self._reserve_budget(
                    route, request, routed
                )
                if budget_denial is not None:
                    breaker.abandon_probe()
                    if model_breaker is not None:
                        model_breaker.abandon_probe()
                    await self._record(request, route, "denied", error_kind=budget_denial)
                    break  # se prueba la siguiente ruta, por ejemplo una local
                started = time.perf_counter()
                emitted = False
                final: InferenceMetrics | None = None
                try:
                    async for chunk in stream_completion(provider, routed):
                        if chunk.done:
                            final = (chunk.metrics or InferenceMetrics()).model_copy(
                                update={"model": route.model, "fallbacks_used": index}
                            )
                            chunk = chunk.model_copy(update={"metrics": final})
                        else:
                            emitted = True
                        yield chunk
                    if final is None and not emitted and request.model_fallbacks is not None:
                        raise ProviderError("El modelo terminó sin responder")
                except ProviderError as exc:
                    latency = (time.perf_counter() - started) * 1000
                    if isinstance(exc, ProviderUnavailableError):
                        breaker.failure()
                        if model_breaker is not None:
                            model_breaker.abandon_probe()
                    else:
                        breaker.abandon_probe()
                        if model_breaker is not None:
                            model_breaker.failure()
                    await self._record(
                        request,
                        route,
                        "error",
                        latency_ms=latency,
                        error_kind=type(exc).__name__,
                        error=exc,
                        reservation_id=reservation_id,
                        reserved_cost_usd=reserved_cost,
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
                    breaker.abandon_probe()
                    if model_breaker is not None:
                        model_breaker.abandon_probe()
                    await self._record(
                        request,
                        route,
                        "error",
                        latency_ms=(time.perf_counter() - started) * 1000,
                        error_kind=type(exc).__name__,
                        error=exc,
                        reservation_id=reservation_id,
                        reserved_cost_usd=reserved_cost,
                    )
                    if request.model_fallbacks is not None and index < len(routes) - 1:
                        break  # router: se prueba el siguiente modelo de la cadena
                    raise
                except (asyncio.CancelledError, GeneratorExit):
                    # La reserva se consume conservadoramente: el proveedor pudo procesar
                    # la petición.
                    breaker.abandon_probe()
                    if model_breaker is not None:
                        model_breaker.abandon_probe()
                    await asyncio.shield(
                        self._record(
                            request,
                            route,
                            "error",
                            latency_ms=(time.perf_counter() - started) * 1000,
                            error_kind="cancelled",
                            reservation_id=reservation_id,
                            reserved_cost_usd=reserved_cost,
                        )
                    )
                    raise
                except Exception as exc:
                    breaker.abandon_probe()
                    if model_breaker is not None:
                        model_breaker.abandon_probe()
                    await self._record(
                        request,
                        route,
                        "error",
                        latency_ms=(time.perf_counter() - started) * 1000,
                        error_kind=type(exc).__name__,
                        error=exc,
                        reservation_id=reservation_id,
                        reserved_cost_usd=reserved_cost,
                    )
                    raise
                else:
                    breaker.success()
                    if model_breaker is not None:
                        model_breaker.success()
                    await self._record_stream(
                        request, route, started, final, None, reservation_id, reserved_cost
                    )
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
        reservation_id: str | None = None,
        reserved_cost_usd: float | None = None,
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
        await self._record(
            request,
            route,
            "ok",
            result=result,
            error_kind=error_kind,
            reservation_id=reservation_id,
            reserved_cost_usd=reserved_cost_usd,
        )

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        chars = sum(len(m.content) for m in request.messages)
        if chars > self._policy.max_input_chars:
            raise PolicyError("La entrada supera el límite permitido")

        last_error: ProviderError | None = None
        routes = await self._routes_for(request)
        for index, route in enumerate(routes):
            model_breaker = self._model_breaker(request, route)
            # Primero la consulta sin efectos: no se gasta la sonda del proveedor en un modelo
            # en pausa.
            if model_breaker is not None and model_breaker.state == "open":
                await self._record(request, route, "denied", error_kind="model_circuit_open")
                if last_error is None:
                    last_error = ProviderUnavailableError("Modelo en pausa tras varios fallos")
                continue
            denial = await self._denial(route)
            if denial is not None:
                await self._record(request, route, "denied", error_kind=denial)
                if denial == "circuit_open" and last_error is None:
                    last_error = ProviderUnavailableError("Proveedor en pausa tras varios fallos")
                continue
            if model_breaker is not None and not model_breaker.allow():
                # Otra petición se llevó la única sonda del modelo entre la consulta y aquí.
                self._breakers[route.provider].abandon_probe()
                if last_error is None:
                    last_error = ProviderUnavailableError("Modelo en pausa tras varios fallos")
                continue
            try:
                result = await self._attempt(route, request)
            except BudgetDeniedError:
                if model_breaker is not None:
                    model_breaker.abandon_probe()
                continue
            except ProviderError as exc:
                if model_breaker is not None:
                    if isinstance(exc, ProviderUnavailableError):
                        model_breaker.abandon_probe()
                    else:
                        model_breaker.failure()
                last_error = exc  # se prueba la siguiente ruta (si la hay y está permitida)
                continue
            except ModelNotAvailableError:
                if model_breaker is not None:
                    model_breaker.abandon_probe()
                if request.model_fallbacks is not None and index < len(routes) - 1:
                    continue
                raise
            except BaseException:
                if model_breaker is not None:
                    model_breaker.abandon_probe()
                raise
            if model_breaker is not None:
                model_breaker.success()
            metrics = (result.metrics or InferenceMetrics()).model_copy(
                update={"model": route.model, "fallbacks_used": index}
            )
            return result.model_copy(update={"metrics": metrics})

        if last_error is not None:
            raise last_error
        raise PolicyError("Ningún proveedor permitido por la política")

    async def _denial(self, route: Route) -> str | None:
        if route.provider in self._cloud:
            if not self._policy.allow_cloud:
                return "cloud_disabled"
            # Filtro previo, no autorización: la reserva atómica de `_reserve_budget` es la que
            # autoriza el gasto. Rechazar aquí un mes ya agotado evita gastar la única sonda de
            # un circuito semiabierto (abandonarla reinicia el cooldown). Una carrera entre esta
            # lectura y la reserva solo puede llevar a que la reserva deniegue después.
            budget = self._policy.cloud_monthly_budget_usd
            if budget is not None and self._usage is not None:
                spent = await asyncio.to_thread(self._usage.month_cost_usd)
                if spent >= budget:
                    return "budget_exceeded"
        # Lo último: `allow()` gasta la sonda de un circuito semiabierto.
        if not self._breakers[route.provider].allow():
            return "circuit_open"
        return None

    def _reserved_cost(
        self, route: Route, request: CompletionRequest, routed: CompletionRequest
    ) -> float | None:
        """Cota superior conservadora del coste de una llamada cloud.

        Para Bedrock, los bytes UTF-8 de entrada más un margen por mensaje acotan los tokens de
        entrada; la salida queda limitada por max_output_tokens. SageMaker usa un techo fijo por
        invocación porque factura el endpoint/instancia y no necesariamente tokens.
        """
        if route.provider not in self._cloud:
            return 0.0
        fixed_cap = self._max_request_costs.get(route.provider)
        if fixed_cap is not None:
            return fixed_cap if math.isfinite(fixed_cap) and fixed_cap > 0 else None
        price = self._prices.get((route.provider, route.model))
        if price is None or price.input_per_1k <= 0 or price.output_per_1k <= 0:
            return None
        # No usamos tokens observados ni una estimación media para autorizar gasto. El límite
        # de entrada se calcula con el máximo de caracteres admitido por política y un factor
        # conservador por tokenización; así el presupuesto no depende de la longitud del prompt
        # concreto ni queda infravalorado por scripts/idiomas con tokenización menos eficiente.
        input_upper_bound = self._policy.max_input_chars * 4 + len(routed.messages) * 32
        output_upper_bound = routed.max_output_tokens or self._policy.max_output_tokens
        estimate = estimate_cost(price, input_upper_bound, output_upper_bound)
        if estimate is None or not math.isfinite(estimate) or estimate <= 0:
            return None
        return estimate

    async def _reserve_budget(
        self, route: Route, request: CompletionRequest, routed: CompletionRequest
    ) -> tuple[str | None, float | None, str | None]:
        if route.provider not in self._cloud:
            return None, 0.0, None
        budget = self._policy.cloud_monthly_budget_usd
        if not self._policy.allow_cloud or budget is None or self._usage is None:
            return None, None, "cloud_budget_unavailable"
        reserved_cost = self._reserved_cost(route, request, routed)
        if reserved_cost is None:
            return None, None, "cloud_cost_unknown"
        reservation_id = await asyncio.to_thread(
            self._usage.reserve_month_budget,
            budget_usd=budget,
            reserved_usd=reserved_cost,
        )
        if reservation_id is None:
            return None, None, "budget_exceeded"
        return reservation_id, reserved_cost, None

    async def _attempt(self, route: Route, request: CompletionRequest) -> CompletionResult:
        policy = self._policy
        routed = self._routed(route, request)
        provider = self._providers[route.provider]
        breaker = self._breakers[route.provider]
        error: ProviderError | None = None

        for attempt in range(policy.max_retries + 1):
            if attempt > 0 and not breaker.allow():
                break  # el fallo anterior abrió el circuito: no se vuelve a llamar al proveedor
            reservation_id, reserved_cost, denial = await self._reserve_budget(
                route, request, routed
            )
            if denial is not None:
                breaker.abandon_probe()
                await self._record(request, route, "denied", error_kind=denial)
                raise BudgetDeniedError(
                    "Presupuesto cloud agotado o coste de la invocación no estimable"
                )

            started = time.perf_counter()
            try:
                result = await provider.complete(routed)
            except ProviderUnavailableError as exc:
                error = exc
                breaker.failure()
                await self._record(
                    request,
                    route,
                    "error",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_kind=type(exc).__name__,
                    error=exc,
                    reservation_id=reservation_id,
                    reserved_cost_usd=reserved_cost,
                )
                if attempt < policy.max_retries and breaker.state != "open":
                    await self._sleep(policy.retry_backoff_seconds * 2**attempt)
                    continue
                break
            except ModelNotAvailableError as exc:
                # No se llegó a generar contenido; conservar la reserva es el criterio seguro
                # cuando el proveedor cloud ya recibió la invocación.
                breaker.abandon_probe()
                await self._record(
                    request,
                    route,
                    "error",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_kind=type(exc).__name__,
                    error=exc,
                    reservation_id=reservation_id,
                    reserved_cost_usd=reserved_cost,
                )
                raise
            except ProviderError as exc:
                error = exc
                breaker.abandon_probe()
                await self._record(
                    request,
                    route,
                    "error",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_kind=type(exc).__name__,
                    error=exc,
                    reservation_id=reservation_id,
                    reserved_cost_usd=reserved_cost,
                )
                break
            except asyncio.CancelledError:
                breaker.abandon_probe()
                await asyncio.shield(
                    self._record(
                        request,
                        route,
                        "error",
                        latency_ms=(time.perf_counter() - started) * 1000,
                        error_kind="cancelled",
                        reservation_id=reservation_id,
                        reserved_cost_usd=reserved_cost,
                    )
                )
                raise
            except Exception as exc:
                breaker.abandon_probe()
                await self._record(
                    request,
                    route,
                    "error",
                    latency_ms=(time.perf_counter() - started) * 1000,
                    error_kind=type(exc).__name__,
                    error=exc,
                    reservation_id=reservation_id,
                    reserved_cost_usd=reserved_cost,
                )
                raise
            else:
                breaker.success()
                await self._record(
                    request,
                    route,
                    "ok",
                    result=result,
                    reservation_id=reservation_id,
                    reserved_cost_usd=reserved_cost,
                )
                return result

        assert error is not None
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
        if error is not None:
            fields["detail"] = str(error)[:300]
            http_status = getattr(error, "status", None)
            if isinstance(http_status, int):
                fields["provider_status"] = http_status
        if result is not None and result.metrics is not None:
            fields["load_ms"] = result.metrics.load_ms
            fields["output_tokens"] = result.output_tokens
            # Solo números: sirven para ver si la caché de prompt se reutilizó (sin texto).
            fields["prompt_tokens"] = result.metrics.prompt_tokens
            fields["prompt_cached_tokens"] = result.metrics.prompt_cached_tokens
            fields["prompt_eval_ms"] = result.metrics.prompt_eval_ms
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
        reservation_id: str | None = None,
        reserved_cost_usd: float | None = None,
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
                reservation_id=reservation_id,
                reserved_cost_usd=reserved_cost_usd,
            )
        except Exception:  # el registro de uso nunca debe tumbar una respuesta ya obtenida
            logger.exception("No se pudo registrar el uso del modelo")
