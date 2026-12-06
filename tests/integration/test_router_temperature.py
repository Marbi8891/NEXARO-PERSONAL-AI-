"""NEXARO Router y temperatura de punta a punta (ADR-0032), con el gateway real y un proveedor
de pruebas que lista modelos (no es una prueba contra Ollama real)."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from tests.conftest import HEADERS
from tests.integration.test_model_selection import ListingFake

Factory = Callable[..., TestClient]


@pytest.fixture
def provider() -> ListingFake:
    fake = ListingFake()
    fake.installed = ["qwen2.5:3b", "qwen2.5-coder:3b"]
    return fake


@pytest.fixture
def app(settings: Settings, provider: ListingFake) -> Any:
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    return create_app(settings, chat_provider=gateway)


def chat(client: TestClient, message: str, **extra: Any) -> Any:
    return client.post("/api/chat", json={"message": message, **extra}, headers=HEADERS)


def test_models_endpoint_reports_the_router(logged_in: Factory) -> None:
    body = logged_in("alice@example.com").get("/api/models").json()
    assert body["router"]["available"] is True
    assert set(body["router"]["tasks"]) == {"coding", "writing", "reasoning", "general"}


def test_router_picks_an_installed_model_and_reports_it(
    logged_in: Factory, provider: ListingFake
) -> None:
    alice = logged_in("alice@example.com")
    body = chat(alice, "Depura este script de Python", model="router").json()
    assert provider.requests[-1].model == "qwen2.5-coder:3b"
    assert body["routing"] == {
        "task": "coding",
        "model": "qwen2.5-coder:3b",
        "fallback": False,
        "reason": "Modelo instalado preferido para esta tarea.",
    }
    # La conversación guarda «router»; el modelo elegido en el primer turno se mantiene en los
    # siguientes (ADR-0047): cambiar de modelo invalidaría la caché de prompt del proveedor.
    conversation_id = body["conversation_id"]
    stored = alice.get(f"/api/conversations/{conversation_id}").json()["conversation"]
    assert stored["model"] == "router"
    more_code = chat(alice, "Y ahora corrige este bug", conversation_id=conversation_id).json()
    assert more_code["routing"]["model"] == "qwen2.5-coder:3b"
    assert more_code["routing"]["pinned"] is True
    assert provider.requests[-1].model == "qwen2.5-coder:3b"
    # Revisión B1: un mensaje que no es de código deja el especialista una sola vez y fija el
    # modelo general (fijado, el de código respondía mal a todo lo demás).
    follow = chat(alice, "¿Qué tal estás?", conversation_id=conversation_id).json()
    assert follow["routing"]["task"] == "general"  # la tarea se sigue clasificando
    assert follow["routing"]["model"] == "qwen2.5:3b"
    assert "pinned" not in follow["routing"]
    assert provider.requests[-1].model == "qwen2.5:3b"
    back_to_code = chat(alice, "Depura otro script", conversation_id=conversation_id).json()
    assert back_to_code["routing"]["model"] == "qwen2.5:3b"  # no vuelve al especialista
    assert back_to_code["routing"]["pinned"] is True
    # Una conversación nueva vuelve a elegir según su primer mensaje.
    fresh = chat(alice, "¿Qué tal estás?", model="router").json()
    assert fresh["routing"]["model"] == "qwen2.5:3b"
    assert "pinned" not in fresh["routing"]
    assert provider.requests[-1].model == "qwen2.5:3b"


def test_pinned_model_is_replaced_when_it_is_no_longer_installed(
    logged_in: Factory, provider: ListingFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    assert first["routing"]["model"] == "qwen2.5-coder:3b"
    provider.installed = ["qwen2.5:3b"]  # el modelo fijado se desinstala
    follow = chat(alice, "Y ahora otro error", conversation_id=first["conversation_id"]).json()
    assert follow["routing"]["model"] == "qwen2.5:3b"
    assert "pinned" not in follow["routing"]
    provider.installed = [
        "qwen2.5:3b",
        "qwen2.5-coder:3b",
    ]  # vuelve a estar, pero ya se eligió otro
    again = chat(alice, "Depura otra cosa", conversation_id=first["conversation_id"]).json()
    assert again["routing"]["model"] == "qwen2.5:3b"
    assert again["routing"]["pinned"] is True


def test_conversation_started_in_general_keeps_the_general_model_for_code(
    logged_in: Factory, provider: ListingFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "¿Qué tal estás?", model="router").json()
    assert first["routing"]["model"] == "qwen2.5:3b"
    code = chat(alice, "Depura este script", conversation_id=first["conversation_id"]).json()
    assert code["routing"]["task"] == "coding"
    assert code["routing"]["model"] == "qwen2.5:3b"
    assert code["routing"]["pinned"] is True


def test_explicit_model_choice_is_never_overridden_by_a_pin(
    logged_in: Factory, provider: ListingFake
) -> None:
    alice = logged_in("alice@example.com")
    first = chat(alice, "Depura este script de Python", model="router").json()
    follow = chat(
        alice, "hola", conversation_id=first["conversation_id"], model="qwen2.5:3b"
    ).json()
    assert "routing" not in follow
    assert provider.requests[-1].model == "qwen2.5:3b"


def test_router_without_a_preferred_model_uses_the_configured_chain(
    logged_in: Factory, provider: ListingFake
) -> None:
    provider.installed = ["mistral:7b"]  # ninguna familia preferida para redacción
    body = chat(logged_in("alice@example.com"), "Redacta un correo", model="router").json()
    assert body["routing"]["fallback"] is True
    assert body["routing"]["model"] == "qwen2.5:3b"
    assert provider.requests[-1].model_override is None  # «Automático», con sus respaldos


def test_without_router_the_response_is_unchanged(logged_in: Factory) -> None:
    body = chat(logged_in("alice@example.com"), "hola").json()
    assert "routing" not in body


def test_temperature_reaches_the_provider_and_is_validated(
    logged_in: Factory, provider: ListingFake
) -> None:
    alice = logged_in("alice@example.com")
    assert chat(alice, "hola", temperature=0.3).status_code == 200
    assert provider.requests[-1].temperature == 0.3
    assert chat(alice, "hola").status_code == 200
    assert provider.requests[-1].temperature is None  # sin enviarla: la del modelo
    assert chat(alice, "hola", temperature=2.1).status_code == 422
    assert chat(alice, "hola", temperature=-0.1).status_code == 422


def test_stream_emits_the_routing_event(logged_in: Factory) -> None:
    import json

    alice = logged_in("alice@example.com")
    response = alice.post(
        "/api/chat/stream",
        json={"message": "Analiza las alternativas", "model": "router", "temperature": 1.2},
        headers=HEADERS,
    )
    events = [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]
    names = [e["event"] for e in events]
    assert names[0] == "start" and names[1] == "routing"
    assert events[1]["routing"]["task"] == "reasoning"
    assert events[0]["context"]["model"] == "router"
