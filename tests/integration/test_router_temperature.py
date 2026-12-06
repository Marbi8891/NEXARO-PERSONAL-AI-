"""NEXARO Router y temperatura de punta a punta (ADR-0032, ADR-0049), con el gateway real y un
proveedor de pruebas que lista modelos y puede fallar por modelo (no es una prueba contra Ollama
real: esa está en tests/integration/test_router_ollama_live.py y solo corre con Ollama)."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ProviderTimeoutError, ProviderUnavailableError
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.schemas import CompletionRequest, CompletionResult
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from tests.conftest import HEADERS
from tests.integration.test_model_selection import ListingFake

Factory = Callable[..., TestClient]


class RouterFake(ListingFake):
    """Lista modelos y falla, si se pide, solo con ciertos modelos."""

    def __init__(self) -> None:
        super().__init__()
        self.installed = ["qwen2.5:3b", "qwen2.5-coder:3b", "llama3.2:latest"]
        self.failing: dict[str, Exception] = {}

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        error = self.failing.get(request.model)
        if error is not None:
            raise error
        return CompletionResult(
            content=f"respuesta de {request.model}", model=request.model, provider=self.name
        )


@pytest.fixture
def provider() -> RouterFake:
    return RouterFake()


@pytest.fixture
def app(settings: Settings, provider: RouterFake) -> Any:
    policy = GatewayPolicy(max_retries=0, breaker_threshold=2)
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], policy)
    return create_app(settings, chat_provider=gateway)


def chat(client: TestClient, message: str, **extra: Any) -> Any:
    return client.post("/api/chat", json={"message": message, **extra}, headers=HEADERS)


def test_models_endpoint_reports_the_router_and_its_topics(logged_in: Factory) -> None:
    body = logged_in("alice@example.com").get("/api/models").json()
    assert body["router"]["available"] is True
    assert body["router"]["tasks"][-1] == "general" and len(body["router"]["tasks"]) == 8
    assert body["router"]["task_names"]["cybersecurity"] == "ciberseguridad"


def test_router_status_endpoint_needs_a_session_and_reports_models(
    client: TestClient, logged_in: Factory
) -> None:
    assert client.get("/api/router/models").status_code == 401
    body = logged_in("alice@example.com").get("/api/router/models").json()
    assert body["available"] is True
    assert body["models"][0]["name"] == "qwen2.5:3b"  # el configurado primero
    coder = next(m for m in body["models"] if m["name"] == "qwen2.5-coder:3b")
    assert coder["declared"]["specialties"]["coding"] == "specialist"
    assert "base_url" not in json.dumps(body)


def test_router_changes_model_between_turns_and_keeps_the_history(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    assert provider.requests[-1].model == "qwen2.5-coder:3b"
    assert first["routing"]["task"] == "coding"
    assert first["routing"]["reason"] == "Modelo especializado en programación."
    assert first["routing"]["served_model"] == "qwen2.5-coder:3b"
    conversation_id = first["conversation_id"]
    stored = alice.get(f"/api/conversations/{conversation_id}").json()["conversation"]
    assert stored["model"] == "router"  # la conversación guarda «router», no un modelo fijo

    more = chat(alice, "Y ahora corrige este bug del script", conversation_id=conversation_id)
    assert more.json()["routing"]["reason_code"] == "kept"

    other = chat(alice, "¿Qué tal estás?", conversation_id=conversation_id).json()
    assert other["routing"]["task"] == "general"
    assert other["routing"]["model"] == "qwen2.5:3b" and other["routing"]["switched"] is True
    sent = provider.requests[-1]
    assert sent.model == "qwen2.5:3b"
    # El historial completo llega al modelo nuevo: preguntas y respuestas del otro modelo.
    contents = [m.content for m in sent.messages]
    assert any("Depura este script de Python" in c for c in contents)
    assert any("respuesta de qwen2.5-coder:3b" in c for c in contents)

    back = chat(alice, "Vuelve al código: corrige el script", conversation_id=conversation_id)
    assert back.json()["routing"]["model"] == "qwen2.5-coder:3b"


def test_uninstalled_model_is_not_chosen_in_the_next_turn(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    provider.installed = ["qwen2.5:3b"]
    follow = chat(alice, "Y ahora otro script", conversation_id=first["conversation_id"]).json()
    assert follow["routing"]["model"] == "qwen2.5:3b"
    assert provider.requests[-1].model == "qwen2.5:3b"


def test_reinstalled_specialist_is_chosen_again(logged_in: Factory, provider: RouterFake) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    provider.installed = ["qwen2.5:3b"]
    chat(alice, "Y ahora otro script", conversation_id=first["conversation_id"])
    provider.installed = ["qwen2.5:3b", "qwen2.5-coder:3b"]
    again = chat(alice, "Depura otra función en Python", conversation_id=first["conversation_id"])
    assert again.json()["routing"]["model"] == "qwen2.5-coder:3b"


def test_conversation_started_in_general_can_move_to_the_code_model(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "¿Qué tal estás?", model="router").json()
    assert first["routing"]["model"] == "qwen2.5:3b"
    code = chat(alice, "Depura este script", conversation_id=first["conversation_id"]).json()
    assert code["routing"]["task"] == "coding"
    assert code["routing"]["model"] == "qwen2.5-coder:3b"
    assert code["routing"]["switched"] is True
    assert provider.requests[-1].model == "qwen2.5-coder:3b"


def test_explicit_model_choice_is_never_routed(logged_in: Factory, provider: RouterFake) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    follow = chat(alice, "hola", conversation_id=first["conversation_id"], model="llama3.2:latest")
    assert "routing" not in follow.json()
    assert provider.requests[-1].model == "llama3.2:latest"
    assert provider.requests[-1].model_fallbacks is None


def test_explicit_model_that_fails_is_not_replaced(
    logged_in: Factory, provider: RouterFake
) -> None:
    provider.failing["llama3.2:latest"] = ProviderTimeoutError("lento")
    response = chat(logged_in("alice@example.com"), "hola", model="llama3.2:latest")
    assert response.status_code >= 500
    assert [r.model for r in provider.requests] == ["llama3.2:latest"]


def test_router_falls_back_to_the_next_model_when_the_chosen_one_fails(
    logged_in: Factory, provider: RouterFake
) -> None:
    provider.failing["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    body = chat(logged_in("alice@example.com"), "Depura este script", model="router").json()
    assert body["routing"]["model"] == "qwen2.5-coder:3b"  # lo que eligió el router
    assert body["routing"]["served_model"] == "qwen2.5:3b"  # quién respondió
    assert body["answer"] == "respuesta de qwen2.5:3b"
    assert [r.model for r in provider.requests] == ["qwen2.5-coder:3b", "qwen2.5:3b"]


def test_model_circuit_breaker_pauses_a_failing_model(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    provider.failing["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    for _ in range(2):  # breaker_threshold=2
        chat(alice, "Depura este script", model="router")
    provider.requests.clear()
    body = chat(alice, "Depura otro script", model="router").json()
    assert body["routing"]["model"] != "qwen2.5-coder:3b"  # en pausa: ya no se elige
    assert "qwen2.5-coder:3b" not in [r.model for r in provider.requests]
    status = alice.get("/api/router/models").json()
    coder = next(m for m in status["models"] if m["name"] == "qwen2.5-coder:3b")
    assert coder["available"] is False and coder["excluded"]


def test_provider_down_does_not_cascade_through_every_model(
    logged_in: Factory, provider: RouterFake
) -> None:
    error = ProviderUnavailableError("caído")
    provider.failing = dict.fromkeys(provider.installed, error)
    response = chat(logged_in("alice@example.com"), "Depura este script", model="router")
    assert response.status_code >= 500
    # Un intento por modelo de la cadena como mucho (elegido + 2 de respaldo), sin bucles.
    assert len(provider.requests) <= 3


def test_router_can_be_told_not_to_use_fallbacks(logged_in: Factory, provider: RouterFake) -> None:
    provider.failing["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    response = chat(
        logged_in("alice@example.com"), "Depura este script", model="router", router_fallback=False
    )
    assert response.status_code >= 500
    assert [r.model for r in provider.requests] == ["qwen2.5-coder:3b"]


def test_user_preferences_are_validated_and_applied(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    body = chat(
        alice,
        "Redacta un correo",
        model="router",
        router_preferences={"writing": "llama3.2:latest"},
    ).json()
    assert body["routing"]["model"] == "llama3.2:latest"
    assert body["routing"]["reason_code"] == "user_preference"
    bad = chat(alice, "hola", model="router", router_preferences={"cocina": "llama3.2:latest"})
    assert bad.status_code == 422
    bad = chat(alice, "hola", model="router", router_preferences={"writing": "a b; rm -rf"})
    assert bad.status_code == 422


def test_router_without_a_compatible_model_uses_the_configured_chain(
    logged_in: Factory, provider: RouterFake
) -> None:
    provider.installed = ["deepseek-r1:14b"]
    body = chat(logged_in("alice@example.com"), "Redacta un correo", model="router").json()
    assert body["routing"]["fallback"] is True
    assert body["routing"]["model"] == "qwen2.5:3b"
    assert provider.requests[-1].model_override is None  # «Automático», con sus respaldos


def test_without_router_the_response_is_unchanged(logged_in: Factory) -> None:
    body = chat(logged_in("alice@example.com"), "hola").json()
    assert "routing" not in body


def test_temperature_reaches_the_provider_and_is_validated(
    logged_in: Factory, provider: RouterFake
) -> None:
    alice = logged_in("alice@example.com")
    assert chat(alice, "hola", temperature=0.3).status_code == 200
    assert provider.requests[-1].temperature == 0.3
    assert chat(alice, "hola").status_code == 200
    assert provider.requests[-1].temperature is None  # sin enviarla: la del modelo
    assert chat(alice, "hola", temperature=2.1).status_code == 422
    assert chat(alice, "hola", temperature=-0.1).status_code == 422


def _events(response: Any) -> list[dict[str, Any]]:
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


def test_stream_emits_the_routing_event_and_the_served_model(logged_in: Factory) -> None:
    alice = logged_in("alice@example.com")
    response = alice.post(
        "/api/chat/stream",
        json={"message": "Analiza las alternativas", "model": "router", "temperature": 1.2},
        headers=HEADERS,
    )
    events = _events(response)
    names = [e["event"] for e in events]
    assert names[0] == "start" and names[1] == "routing"
    assert events[1]["routing"]["task"] == "reasoning"
    assert events[0]["context"]["model"] == "router"
    done = next(e for e in events if e["event"] == "done")
    assert done["metrics"]["model"] == events[1]["routing"]["model"]
    assert done["metrics"]["fallbacks_used"] == 0


def test_stream_falls_back_before_emitting_anything(
    logged_in: Factory, provider: RouterFake
) -> None:
    provider.failing["qwen2.5-coder:3b"] = ProviderTimeoutError("lento")
    response = logged_in("alice@example.com").post(
        "/api/chat/stream",
        json={"message": "Depura este script", "model": "router"},
        headers=HEADERS,
    )
    events = _events(response)
    done = next(e for e in events if e["event"] == "done")
    assert done["metrics"]["model"] == "qwen2.5:3b" and done["metrics"]["fallbacks_used"] == 1
    tokens = "".join(e["content"] for e in events if e["event"] == "token")
    assert tokens == "respuesta de qwen2.5:3b"
