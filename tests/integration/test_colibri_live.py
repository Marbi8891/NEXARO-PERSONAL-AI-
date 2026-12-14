"""ColibriProvider contra un servidor Colibrì DE VERDAD. Opcionales: se saltan sin configuración.

1. Contrato con el gateway HTTP real de Colibrì y un motor falso (sin pesos, rápido):

       COLIBRI_SOURCE_DIR=/ruta/a/colibri/c pytest -m colibri tests/integration/test_colibri_live.py

   Valida rutas, SSE, errores, autenticación y cancelación del código de Colibrì. NO prueba
   inferencia.

2. Servidor real con modelo (`coli serve` en marcha):

       COLIBRI_TEST_BASE_URL=http://127.0.0.1:8000 COLIBRI_TEST_MODEL=<model-id> \\
           [COLIBRI_TEST_API_KEY=...] pytest -m colibri tests/integration/test_colibri_live.py

   Una respuesta corta (pocos tokens). No descarga ni cambia modelos.
"""

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import AsyncGenerator, Iterator
from pathlib import Path
from typing import cast

import httpx
import pytest

from ai_gateway.errors import ModelNotAvailableError, ProviderHTTPError
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.providers.colibri import ColibriProvider
from ai_gateway.schemas import ChatMessage, CompletionRequest, StreamChunk

SOURCE = os.environ.get("COLIBRI_SOURCE_DIR")
LIVE_URL = os.environ.get("COLIBRI_TEST_BASE_URL")
LIVE_MODEL = os.environ.get("COLIBRI_TEST_MODEL")
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "colibri_contract_server.py"
KEY = "clave-de-prueba"

pytestmark = pytest.mark.colibri


def ask(model: str, content: str = "Di hola en una palabra.") -> CompletionRequest:
    return CompletionRequest(
        model=model,
        messages=[ChatMessage(role="user", content=content)],
        max_output_tokens=16,
        timeout_seconds=600,
    )


# --- 1. Contrato con el gateway real de Colibrì -------------------------------------------------


@pytest.fixture(scope="module")
def contract() -> Iterator[tuple[str, str]]:
    if not SOURCE:
        pytest.skip("sin COLIBRI_SOURCE_DIR: no hay código de Colibrì para la prueba de contrato")
    process = subprocess.Popen(  # noqa: S603  # nosec B603 - intérprete y script del repo
        [sys.executable, "-I", str(SCRIPT), SOURCE, "--api-key", KEY],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert process.stdout is not None
        info = json.loads(process.stdout.readline())
        yield f"http://127.0.0.1:{info['port']}", str(info["model"])
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_contract_health_models_and_details(contract: tuple[str, str]) -> None:
    url, model = contract

    async def run() -> None:
        provider = ColibriProvider(url, api_key=KEY)
        try:
            assert await provider.health() is True
            assert [m["name"] for m in await provider.list_models()] == [model]
            details = await provider.show_model(model)
            assert details["capabilities"] and "chat" in details["capabilities"]
            assert [m["name"] for m in await provider.loaded_models()] == [model]
        finally:
            await provider.aclose()

    asyncio.run(run())


def test_contract_complete_and_stream(contract: tuple[str, str]) -> None:
    url, model = contract

    async def run() -> None:
        provider = ColibriProvider(url, api_key=KEY)
        try:
            result = await provider.complete(ask(model))
            assert result.content == "Hola desde Colibrì"
            assert (result.input_tokens, result.output_tokens) == (7, 3)
            chunks = [c async for c in provider.stream(ask(model))]
            assert "".join(c.content for c in chunks) == "Hola desde Colibrì"
            final = chunks[-1].metrics
            assert chunks[-1].done and final is not None
            assert (final.prompt_tokens, final.tokens, final.done_reason) == (7, 3, "stop")
        finally:
            await provider.aclose()

    asyncio.run(run())


def test_contract_errors_and_auth(contract: tuple[str, str]) -> None:
    url, model = contract

    async def run() -> None:
        good = ColibriProvider(url, api_key=KEY)
        bad = ColibriProvider(url, api_key="otra")
        try:
            with pytest.raises(ModelNotAvailableError):
                await good.complete(ask("no-existe"))
            with pytest.raises(ModelNotAvailableError):
                [c async for c in good.stream(ask("no-existe"))]
            with pytest.raises(ProviderHTTPError) as info:
                await bad.complete(ask(model))
            assert info.value.status == 401
        finally:
            await good.aclose()
            await bad.aclose()

    asyncio.run(run())


def test_contract_gateway_uses_colibri(contract: tuple[str, str]) -> None:
    url, model = contract

    async def run() -> None:
        provider = ColibriProvider(url, api_key=KEY)
        gateway = Gateway({"colibri": provider}, [Route("colibri", model)], GatewayPolicy())
        try:
            result = await gateway.complete(ask("ignorado"))
            assert result.provider == "colibri" and result.content == "Hola desde Colibrì"
        finally:
            await gateway.aclose()

    asyncio.run(run())


def test_contract_closing_the_stream_cancels_generation(contract: tuple[str, str]) -> None:
    url, model = contract

    async def run() -> None:
        provider = ColibriProvider(url, api_key=KEY)
        try:
            stream = cast(
                AsyncGenerator[StreamChunk, None], provider.stream(ask(model, "respuesta lento"))
            )
            first = await stream.__anext__()
            assert first.content
            await stream.aclose()
        finally:
            await provider.aclose()

    asyncio.run(run())
    # La respuesta completa tardaría ~12 s (600 fragmentos de 0,02 s). Si la ranura se libera
    # enseguida, Colibrì detectó la desconexión y paró el motor. (El motor falso vuelve con
    # normalidad al ver `cancelled()`, así que Colibrì lo cuenta como `completed`, no `cancelled`.)
    metrics = httpx.get(f"{url}/metrics", headers={"Authorization": f"Bearer {KEY}"}).text
    occupied = next(
        float(line.split()[-1])
        for line in metrics.splitlines()
        if line.startswith("colibri_scheduler_slot_duration_seconds_sum")
    )
    assert occupied < 6, f"la generación no se detuvo al cerrar el stream ({occupied:.1f} s)"


# --- 2. Servidor real con modelo ----------------------------------------------------------------


@pytest.fixture
def live() -> tuple[str, str]:
    if not (LIVE_URL and LIVE_MODEL):
        pytest.skip("sin COLIBRI_TEST_BASE_URL y COLIBRI_TEST_MODEL: no hay Colibrì real")
    return LIVE_URL, LIVE_MODEL


def test_live_server_answers_through_the_gateway(live: tuple[str, str]) -> None:
    url, model = live

    async def run() -> None:
        provider = ColibriProvider(url, api_key=os.environ.get("COLIBRI_TEST_API_KEY"))
        gateway = Gateway({"colibri": provider}, [Route("colibri", model)], GatewayPolicy())
        try:
            assert await provider.health() is True
            assert model in [m["name"] for m in await provider.list_models()]
            result = await gateway.complete(ask("ignorado"))
            assert result.content.strip()
            chunks = [c async for c in gateway.stream(ask("ignorado"))]
            assert chunks[-1].done and "".join(c.content for c in chunks).strip()
        finally:
            await gateway.aclose()

    asyncio.run(run())
