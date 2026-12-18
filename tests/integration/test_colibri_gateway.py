"""Colibrì dentro de NEXARO (ADR-0061): Gateway, cortacircuitos, reintentos, respaldo con Ollama,
modelo fijado, registro de uso, inventario/router y la API de chat de punta a punta.

Los proveedores REALES (ColibriProvider y OllamaProvider) hablan con transportes HTTP simulados:
esto prueba la integración en NEXARO, no un servidor Colibrì (ver test_colibri_live.py).
"""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ModelNotAvailableError, ProviderUnavailableError
from ai_gateway.gateway import Gateway, Route
from ai_gateway.model_catalog import ModelInventory
from ai_gateway.policy import GatewayPolicy
from ai_gateway.providers.colibri import ColibriProvider
from ai_gateway.providers.ollama import OllamaProvider
from ai_gateway.router import route
from ai_gateway.schemas import ChatMessage, CompletionRequest, StreamChunk
from ai_gateway.usage import UsageStore
from nexaro_api.bootstrap import all_migrations
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database, run_migrations
from tests.conftest import HEADERS

MODEL = "glm-5.2-colibri"
Factory = Callable[..., TestClient]


class FakeColibri:
    """Servidor `coli serve` simulado: un único modelo, contadores y fallos programables."""

    def __init__(self, model: str = MODEL, context: int | None = 65536) -> None:
        self.model = model
        self.context = context
        self.failures: list[httpx.Response | Exception] = []  # se consumen en orden
        self.calls: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        entry: dict[str, Any] = {"id": self.model, "object": "model", "owned_by": "colibri"}
        entry["capabilities"] = ["chat", "systemone"]
        if self.context:
            entry["context_length"] = self.context
        if path == "/v1/models":
            return httpx.Response(200, json={"object": "list", "data": [entry]})
        if path == f"/v1/models/{self.model}":
            return httpx.Response(200, json=entry)
        assert path == "/v1/chat/completions", path
        body = json.loads(request.content)
        self.calls.append(body)
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        if body["model"] != self.model:
            return httpx.Response(
                404,
                json={"error": {"message": "x", "type": "invalid_request_error",
                                "param": "model", "code": "model_not_found"}},
            )  # fmt: skip
        answer = f"respuesta de {self.model}"
        if not body["stream"]:
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": answer}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 4, "total_tokens": 9},
                },
            )
        events = [
            {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
            {"choices": [{"delta": {"content": answer}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 4}},
        ]
        text = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=text)

    def provider(self) -> ColibriProvider:
        return ColibriProvider("http://127.0.0.1:8000", transport=httpx.MockTransport(self.handler))


def ollama(up: bool = True, calls: list[str] | None = None) -> OllamaProvider:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request.url.path)
        if not up:
            raise httpx.ConnectError("refused")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
        return httpx.Response(
            200,
            json={"message": {"content": "respuesta de ollama"}, "done": True,
                  "prompt_eval_count": 3, "eval_count": 2},
        )  # fmt: skip

    return OllamaProvider("http://ollama:11434", transport=httpx.MockTransport(handler))


@pytest.fixture
def store(tmp_path: Path) -> UsageStore:
    database = Database(tmp_path / "usage.db")
    run_migrations(database, all_migrations())  # esquema real, con las columnas de métricas
    return UsageStore(database)


def ask(**kwargs: Any) -> CompletionRequest:
    return CompletionRequest(
        model="x", messages=[ChatMessage(role="user", content="hola")], **kwargs
    )


async def _sleep(_: float) -> None:
    return None


def gateway(routes: list[Route], providers: dict[str, Any], **policy: Any) -> Gateway:
    store = policy.pop("usage", None)
    return Gateway(providers, routes, GatewayPolicy(**policy), usage=store, sleep=_sleep)


# --- Gateway ------------------------------------------------------------------------------------


def test_colibri_is_used_like_any_provider_and_usage_is_recorded(store: UsageStore) -> None:
    colibri = FakeColibri()
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()}, usage=store)
    result = asyncio.run(gw.complete(ask()))
    assert result.provider == "colibri" and result.content == f"respuesta de {MODEL}"
    assert result.metrics is not None and result.metrics.model == MODEL
    (row,) = store.summary()
    assert (row["provider"], row["model"]) == ("colibri", MODEL)
    assert row["input_tokens"] == 5 and row["output_tokens"] == 4


def test_usage_rows_never_contain_prompt_or_answer(store: UsageStore) -> None:
    colibri = FakeColibri()
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()}, usage=store)
    asyncio.run(gw.complete(ask()))
    with store._database.connect() as db:
        dumped = json.dumps([dict(r) for r in db.execute("SELECT * FROM model_usage")])
    assert "hola" not in dumped and "respuesta de" not in dumped


def test_fallback_from_ollama_down_to_colibri(store: UsageStore) -> None:
    colibri = FakeColibri()
    gw = gateway(
        [Route("ollama", "qwen2.5:3b"), Route("colibri", MODEL)],
        {"ollama": ollama(up=False), "colibri": colibri.provider()},
        usage=store,
    )
    result = asyncio.run(gw.complete(ask()))
    assert result.provider == "colibri"
    assert result.metrics is not None and result.metrics.fallbacks_used == 1
    statuses = sorted((r["provider"], r["status"]) for r in store.summary())
    assert ("colibri", "ok") in statuses and ("ollama", "error") in statuses


def test_fallback_from_colibri_down_to_ollama() -> None:
    colibri = FakeColibri()
    colibri.failures = [httpx.ConnectError("refused")] * 2
    gw = gateway(
        [Route("colibri", MODEL), Route("ollama", "qwen2.5:3b")],
        {"colibri": colibri.provider(), "ollama": ollama()},
    )
    result = asyncio.run(gw.complete(ask()))
    assert result.provider == "ollama" and len(colibri.calls) == 2  # intento + 1 reintento


def test_ollama_only_configuration_never_calls_colibri() -> None:
    """Comportamiento por defecto intacto: sin «colibri» en las rutas no hay ni una llamada."""
    colibri = FakeColibri()
    gw = gateway([Route("ollama", "qwen2.5:3b")], {"ollama": ollama()})
    assert asyncio.run(gw.complete(ask())).provider == "ollama"
    assert colibri.calls == []


def test_queue_full_is_retried_once() -> None:
    colibri = FakeColibri()
    busy = {"error": {"message": "x", "type": "rate_limit_error", "code": "queue_full"}}
    colibri.failures = [httpx.Response(429, json=busy)]
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()})
    assert asyncio.run(gw.complete(ask())).provider == "colibri"
    assert len(colibri.calls) == 2


def test_circuit_breaker_stops_calling_colibri() -> None:
    colibri = FakeColibri()
    colibri.failures = [httpx.Response(503, json={"status": "restarting"})] * 10
    gw = gateway(
        [Route("colibri", MODEL)],
        {"colibri": colibri.provider()},
        breaker_threshold=2,
        breaker_cooldown_seconds=600,
    )
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(gw.complete(ask()))
    assert len(colibri.calls) == 2  # el segundo fallo abre el circuito
    with pytest.raises(ProviderUnavailableError):
        asyncio.run(gw.complete(ask()))
    assert len(colibri.calls) == 2  # circuito abierto: ni una llamada más
    (row,) = asyncio.run(gw.describe())
    assert row["circuit"] == "open"


def test_timeout_is_not_retried() -> None:
    colibri = FakeColibri()
    colibri.failures = [httpx.ReadTimeout("slow")]
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()})
    with pytest.raises(Exception, match="tiempo"):
        asyncio.run(gw.complete(ask()))
    assert len(colibri.calls) == 1


def test_pinned_model_is_never_substituted() -> None:
    """Elección explícita del usuario: si Colibrì no sirve ese modelo, error; nunca Ollama."""
    colibri = FakeColibri()
    ollama_calls: list[str] = []
    gw = gateway(
        [Route("colibri", MODEL), Route("ollama", "qwen2.5:3b")],
        {"colibri": colibri.provider(), "ollama": ollama(calls=ollama_calls)},
    )
    assert asyncio.run(gw.complete(ask(model_override=MODEL))).provider == "colibri"
    with pytest.raises(ModelNotAvailableError):
        asyncio.run(gw.complete(ask(model_override="otro-modelo")))
    assert ollama_calls == [] and len(colibri.calls) == 1


def test_router_fallbacks_only_use_models_colibri_serves() -> None:
    colibri = FakeColibri()
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()})
    result = asyncio.run(gw.complete(ask(model_override="no-servido", model_fallbacks=[MODEL])))
    assert result.model == MODEL and [c["model"] for c in colibri.calls] == [MODEL]


def test_stream_through_gateway_records_metrics(store: UsageStore) -> None:
    colibri = FakeColibri()
    gw = gateway([Route("colibri", MODEL)], {"colibri": colibri.provider()}, usage=store)

    async def collect() -> list[StreamChunk]:
        return [c async for c in gw.stream(ask())]

    chunks = asyncio.run(collect())
    assert "".join(c.content for c in chunks) == f"respuesta de {MODEL}"
    final = chunks[-1].metrics
    assert final is not None and final.model == MODEL and final.tokens == 4
    (row,) = store.summary()
    assert row["status"] == "ok" and row["output_tokens"] == 4


def test_colibri_cannot_manage_models_through_the_gateway() -> None:
    gw = gateway([Route("colibri", MODEL)], {"colibri": FakeColibri().provider()})
    with pytest.raises(ModelNotAvailableError):
        gw.pull_model("otro")
    with pytest.raises(ModelNotAvailableError):
        asyncio.run(gw.embed("x", ["a"], timeout=1))


def test_local_provider_cannot_reach_cloud_routes() -> None:
    """Colibrì es local: con nube desactivada, una ruta cloud ni se construye."""
    with pytest.raises(ValueError, match="nube"):
        Gateway(
            {"colibri": FakeColibri().provider(), "bedrock": object()},  # type: ignore[dict-item]
            [Route("colibri", MODEL), Route("bedrock", "m")],
            GatewayPolicy(),
            cloud=frozenset({"bedrock"}),
        )


# --- Inventario y router ------------------------------------------------------------------------


def test_inventory_profiles_colibri_models_with_measured_and_unknown_fields() -> None:
    gw = gateway([Route("colibri", MODEL)], {"colibri": FakeColibri().provider()})
    (profile,) = asyncio.run(ModelInventory(gw).profiles())
    assert profile.name == MODEL and profile.provider == "colibri"
    assert profile.context_window == 65536  # lo informa Colibrì
    assert profile.loaded is True
    assert profile.declared is False  # sin ficha en router_rules.json: nada inventado
    assert profile.parameters_b is None and profile.tokens_per_second is None


def test_router_can_choose_a_colibri_model() -> None:
    gw = gateway([Route("colibri", MODEL)], {"colibri": FakeColibri().provider()})
    profiles = asyncio.run(ModelInventory(gw).profiles())
    decision = route("Depura este script de Python", profiles)
    assert decision.task == "coding"
    assert MODEL in [s.model for s in decision.ranking]


def test_router_discards_colibri_when_the_context_does_not_fit() -> None:
    gw = gateway([Route("colibri", MODEL)], {"colibri": FakeColibri(context=4096).provider()})
    profiles = asyncio.run(ModelInventory(gw).profiles())
    decision = route("hola", profiles, needed_context=100_000)
    assert MODEL not in [s.model for s in decision.ranking]


# --- API de punta a punta (agentes y productos no saben qué proveedor responde) ----------------


@pytest.fixture
def colibri() -> FakeColibri:
    return FakeColibri()


@pytest.fixture
def app(settings: Settings, colibri: FakeColibri) -> Any:
    gw = Gateway(
        {"colibri": colibri.provider(), "ollama": ollama()},
        [Route("colibri", MODEL), Route("ollama", "qwen2.5:3b")],
        GatewayPolicy(),
    )
    return create_app(settings, chat_provider=gw)


def test_models_endpoint_lists_colibri_without_internal_details(logged_in: Factory) -> None:
    body = logged_in("alice@example.com").get("/api/models").json()
    assert body["provider"] == "colibri" and body["default_model"] == MODEL
    assert [m["name"] for m in body["models"]] == [MODEL]
    assert "127.0.0.1" not in json.dumps(body)


def test_chat_and_router_answer_through_colibri(logged_in: Factory, colibri: FakeColibri) -> None:
    alice = logged_in("alice@example.com")
    plain = alice.post("/api/chat", json={"message": "hola"}, headers=HEADERS)
    assert plain.status_code == 200, plain.text
    routed = alice.post(
        "/api/chat", json={"message": "Depura este script de Python", "model": "router"},
        headers=HEADERS,
    )  # fmt: skip
    assert routed.status_code == 200, routed.text
    assert routed.json()["routing"]["served_model"] == MODEL
    assert {c["model"] for c in colibri.calls} == {MODEL}


def test_chat_stream_through_colibri(logged_in: Factory) -> None:
    alice = logged_in("alice@example.com")
    response = alice.post("/api/chat/stream", json={"message": "hola"}, headers=HEADERS)
    events = [
        json.loads(line[len("data: ") :])
        for line in response.text.split("\n\n")
        if line.startswith("data: ")
    ]
    assert events[0]["event"] == "start" and events[-1]["event"] == "done"
    tokens = "".join(e["content"] for e in events if e["event"] == "token")
    assert tokens == f"respuesta de {MODEL}"
