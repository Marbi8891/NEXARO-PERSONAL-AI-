"""NEXARO AI Council: ejecución paralela y aislada de proveedores registrados.

Este módulo no selecciona un ganador ni modifica políticas. Recoge respuestas
independientes para que una fase de evaluación pueda compararlas con criterios
explícitos. Los proveedores se inyectan desde la raíz de composición.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from ai_gateway.schemas import CompletionRequest, CompletionResult


class CouncilProvider(Protocol):
    """Contrato mínimo compatible con los ChatProvider existentes."""

    @property
    def name(self) -> str: ...

    async def complete(self, request: CompletionRequest) -> CompletionResult: ...


@dataclass(frozen=True)
class CouncilMember:
    member_id: str
    provider_id: str
    model: str
    provider: CouncilProvider
    cloud: bool = False


@dataclass(frozen=True)
class CouncilResponse:
    member_id: str
    provider_id: str
    model: str
    status: Literal["succeeded", "failed", "timeout", "blocked"]
    content: str | None = None
    latency_ms: float | None = None
    error_code: str | None = None


@dataclass(frozen=True)
class CouncilReport:
    responses: tuple[CouncilResponse, ...]
    elapsed_ms: float

    @property
    def succeeded(self) -> int:
        return sum(item.status == "succeeded" for item in self.responses)

    @property
    def failed(self) -> int:
        return sum(item.status in {"failed", "timeout"} for item in self.responses)


class CouncilEngine:
    """Consulta miembros independientes sin concederles autoridad entre sí."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 45.0,
        max_parallel: int = 3,
        max_response_chars: int = 32_000,
    ) -> None:
        if not 1 <= timeout_seconds <= 180:
            raise ValueError("timeout_seconds debe estar entre 1 y 180")
        if not 1 <= max_parallel <= 8:
            raise ValueError("max_parallel debe estar entre 1 y 8")
        if not 1 <= max_response_chars <= 128_000:
            raise ValueError("max_response_chars fuera de rango")
        self._timeout = timeout_seconds
        self._max_parallel = max_parallel
        self._max_response_chars = max_response_chars

    async def run(
        self,
        request: CompletionRequest,
        members: Sequence[CouncilMember],
        *,
        allow_cloud: bool = False,
    ) -> CouncilReport:
        """Ejecuta modelos habilitados; los miembros cloud requieren permiso explícito.

        No transmite user_id, organization_id, api_key_id, experience, agent ni
        project_id al proveedor. El contenido del mensaje sí se transmite al
        proveedor seleccionado y debe estar cubierto por la política de datos.
        """
        if not members:
            raise ValueError("AI Council necesita al menos un miembro")
        identifiers = [member.member_id for member in members]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("member_id debe ser único")
        if any(not m.member_id.strip() or not m.provider_id.strip() or not m.model.strip()
               for m in members):
            raise ValueError("Cada miembro necesita id, proveedor y modelo")

        blocked = [
            CouncilResponse(m.member_id, m.provider_id, m.model, "blocked",
                            error_code="cloud_consent_required")
            for m in members if m.cloud and not allow_cloud
        ]
        enabled = [m for m in members if not m.cloud or allow_cloud]
        semaphore = asyncio.Semaphore(self._max_parallel)
        started = time.perf_counter()

        async def invoke(member: CouncilMember) -> CouncilResponse:
            async with semaphore:
                request_started = time.perf_counter()
                # El proveedor recibe solo el contrato de inferencia, nunca la identidad
                # ni los metadatos de atribución internos de NEXARO.
                safe_request = request.model_copy(update={
                    "model": member.model,
                    "model_override": member.model,
                    "model_fallbacks": None,
                    "user_id": None,
                    "organization_id": None,
                    "api_key_id": None,
                    "experience": None,
                    "agent": None,
                    "project_id": None,
                })
                try:
                    result = await asyncio.wait_for(
                        member.provider.complete(safe_request),
                        timeout=self._timeout,
                    )
                except TimeoutError:
                    return CouncilResponse(
                        member.member_id, member.provider_id, member.model, "timeout",
                        latency_ms=round((time.perf_counter() - request_started) * 1000, 1),
                        error_code="provider_timeout",
                    )
                except asyncio.CancelledError:
                    raise
                except Exception:
                    # No se copia el texto de la excepción: puede contener URL, headers
                    # o datos internos del proveedor.
                    return CouncilResponse(
                        member.member_id, member.provider_id, member.model, "failed",
                        latency_ms=round((time.perf_counter() - request_started) * 1000, 1),
                        error_code="provider_error",
                    )

                content = result.content
                if not isinstance(content, str) or not content.strip():
                    return CouncilResponse(
                        member.member_id, member.provider_id, member.model, "failed",
                        latency_ms=round((time.perf_counter() - request_started) * 1000, 1),
                        error_code="empty_response",
                    )
                return CouncilResponse(
                    member.member_id, member.provider_id, member.model, "succeeded",
                    content=content[:self._max_response_chars],
                    latency_ms=round((time.perf_counter() - request_started) * 1000, 1),
                    error_code=("response_truncated"
                                if len(content) > self._max_response_chars else None),
                )

        results = await asyncio.gather(*(invoke(member) for member in enabled))
        return CouncilReport(
            responses=tuple([*results, *blocked]),
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
        )
