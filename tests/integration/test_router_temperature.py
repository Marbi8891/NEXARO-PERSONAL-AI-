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
    # La conversación recuerda «router», no el modelo concreto: el siguiente turno vuelve a elegir.
    conversation_id = body["conversation_id"]
    stored = alice.get(f"/api/conversations/{conversation_id}").json()["conversation"]
    assert stored["model"] == "router"
    follow = chat(alice, "¿Qué tal estás?", conversation_id=conversation_id).json()
    assert follow["routing"]["task"] == "general"
    assert provider.requests[-1].model == "qwen2.5:3b"


def test_router_keeps_the_coder_model_for_a_correction(
    logged_in: Factory, provider: ListingFake
) -> None:
    """Un seguimiento sin palabras de código («los tests fallan») no cambia de modelo a mitad
    del ciclo generar → corregir."""
    alice = logged_in("alice@example.com")
    first = chat(alice, "Crea una función en Python con tests pytest", model="router").json()
    follow = chat(
        alice, "Los tests fallan, arréglalo", conversation_id=first["conversation_id"]
    ).json()
    assert follow["routing"]["task"] == "coding"
    assert provider.requests[-1].model == "qwen2.5-coder:3b"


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
