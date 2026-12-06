"""NEXARO Router contra un Ollama REAL (ADR-0049). Solo se ejecuta si se indica su URL:

    NEXARO_TEST_OLLAMA_URL=http://127.0.0.1:11434 \\
        pytest tests/integration/test_router_ollama_live.py

No descarga ni borra modelos: usa los que ya hay instalados. La única inferencia es una respuesta
de pocos tokens. Sin la variable, se salta (CI y equipos sin Ollama).
"""

import asyncio
import os

import pytest

from ai_gateway.gateway import Gateway, Route
from ai_gateway.model_catalog import ModelInventory
from ai_gateway.policy import GatewayPolicy
from ai_gateway.providers.ollama.provider import OllamaProvider
from ai_gateway.router import model_key, route
from ai_gateway.schemas import ChatMessage, CompletionRequest

URL = os.environ.get("NEXARO_TEST_OLLAMA_URL")
pytestmark = pytest.mark.skipif(not URL, reason="sin NEXARO_TEST_OLLAMA_URL: no hay Ollama real")


async def _gateway() -> tuple[Gateway, OllamaProvider, list[str]]:
    provider = OllamaProvider(str(URL), keep_alive="5m", num_ctx=2048)
    installed = [m["name"] for m in await provider.list_models()]
    if not installed:
        await provider.aclose()
        pytest.skip("Ollama no tiene modelos instalados")
    gateway = Gateway({"ollama": provider}, [Route("ollama", installed[0])], GatewayPolicy())
    return gateway, provider, installed


def test_inventory_lists_only_what_ollama_has_installed() -> None:
    async def run() -> None:
        gateway, provider, installed = await _gateway()
        try:
            profiles = await ModelInventory(gateway).profiles()
            assert {model_key(p.name) for p in profiles} == {model_key(n) for n in installed}
            for profile in profiles:
                # Medido por Ollama: contexto (si `/api/show` lo da) y si está cargado.
                assert profile.loaded in (True, False)
                assert profile.context_window is None or profile.context_window > 0
            decision = route("Corrige este script de Python", profiles)
            assert decision.model is None or model_key(decision.model) in {
                model_key(n) for n in installed
            }
        finally:
            await provider.aclose()

    asyncio.run(run())


def test_router_request_streams_from_a_real_model_and_reports_it() -> None:
    async def run() -> None:
        gateway, provider, _ = await _gateway()
        try:
            profiles = await ModelInventory(gateway).profiles()
            decision = route("Responde solo con la palabra: listo", profiles)
            if decision.model is None:
                pytest.skip("ningún modelo instalado es apto para el router")
            request = CompletionRequest(
                model="ignored",
                messages=[ChatMessage(role="user", content="Responde solo con la palabra: listo")],
                model_override=decision.model,
                model_fallbacks=list(decision.fallbacks),
                max_output_tokens=8,
            )
            chunks = [chunk async for chunk in gateway.stream(request)]
            final = chunks[-1]
            assert final.done and final.metrics is not None
            assert final.metrics.model in [decision.model, *decision.fallbacks]
            assert "".join(c.content for c in chunks).strip()
        finally:
            await provider.aclose()

    asyncio.run(run())
