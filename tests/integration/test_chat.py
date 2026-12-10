from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import (
    ModelNotAvailableError,
    ProviderError,
    ProviderHTTPError,
    ProviderResourceError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from nexaro_core.security.prompt_injection import OUTPUT_BLOCK_MESSAGE
from tests.conftest import HEADERS, FakeProvider


def post_chat(
    client: TestClient,
    message: str = "hola",
    conversation_id: str | None = None,
    *,
    remember_conversation: bool | None = None,
):
    body: dict[str, Any] = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    if remember_conversation is not None:
        body["remember_conversation"] = remember_conversation
    return client.post("/api/chat", json=body, headers=HEADERS)


def test_chat_stores_both_turns_and_sends_system_prompt(
    client: TestClient, logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    alice = logged_in("alice@example.com")
    reply = post_chat(alice, "hola NEXARO")

    assert reply.status_code == 200
    assert reply.json()["answer"] == "respuesta de prueba"

    sent = provider.requests[0]
    assert sent.messages[0].role == "system"
    assert "NEXARO Personal AI" in sent.messages[0].content
    assert sent.messages[-1].content == "hola NEXARO"

    conversation = alice.get(f"/api/conversations/{reply.json()['conversation_id']}").json()
    assert [m["role"] for m in conversation["messages"]] == ["user", "assistant"]


def test_memory_consent_is_opt_in_and_only_applies_at_creation(
    logged_in: Callable[..., TestClient],
) -> None:
    alice = logged_in("memory-consent@example.com")
    declined = post_chat(alice, "Esta conversación no se recuerda").json()["conversation_id"]
    accepted = post_chat(
        alice, "Esta conversación sí permite recuerdos", remember_conversation=True
    ).json()["conversation_id"]

    declined_detail = alice.get(f"/api/conversations/{declined}").json()["conversation"]
    accepted_detail = alice.get(f"/api/conversations/{accepted}").json()["conversation"]
    assert declined_detail["memory_consent"] is False
    assert accepted_detail["memory_consent"] is True

    # Enviar el campo en un turno posterior no activa el consentimiento retroactivamente.
    post_chat(alice, "Intento tardío", declined, remember_conversation=True)
    declined_after = alice.get(f"/api/conversations/{declined}").json()["conversation"]
    assert declined_after["memory_consent"] is False


def test_history_is_sent_on_follow_up(
    client: TestClient, logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    alice = logged_in("alice@example.com")
    first = post_chat(alice, "uno").json()["conversation_id"]
    post_chat(alice, "dos", first)

    roles = [m.role for m in provider.requests[1].messages]
    assert roles == ["system", "user", "assistant", "user"]


def test_conversation_list_has_title_and_preview(
    client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    alice = logged_in("alice@example.com")
    post_chat(alice, "primera pregunta")
    item = alice.get("/api/conversations").json()["conversations"][0]
    assert item["title"] == "primera pregunta"
    assert item["preview"] == "respuesta de prueba"
    assert item["message_count"] == 2


def test_conversation_id_length_is_bounded(
    client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    alice = logged_in("alice@example.com")
    assert post_chat(alice, "hola", "x" * 65).status_code == 422


def test_provider_timeout_returns_504_with_cause_and_no_internals(
    client: TestClient, logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    alice = logged_in("alice@example.com")
    provider.error = ProviderTimeoutError("detalle interno http://ollama:11434")
    response = post_chat(alice)

    assert response.status_code == 504
    assert response.json()["detail"]["code"] == "model_timeout"
    assert "11434" not in response.text and "http://" not in response.text


def test_health_reports_provider_state_without_details(
    client: TestClient, provider: FakeProvider
) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    provider.healthy = False
    response = client.get("/api/health")
    assert response.status_code == 503
    assert "detail" in response.json() and "interno" not in response.text


def test_security_headers_are_present(client: TestClient) -> None:
    headers = client.get("/api/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"


def test_liveness_does_not_depend_on_provider(client: TestClient, provider: FakeProvider) -> None:
    provider.healthy = False
    assert client.get("/api/health/live").json() == {"status": "ok"}


def test_policy_violation_returns_422_without_details(
    client: TestClient, logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    from ai_gateway.errors import PolicyError

    provider.error = PolicyError("La entrada supera el límite permitido")
    alice = logged_in("alice@example.com")
    assert post_chat(alice, "hola").status_code == 422


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (ProviderTimeoutError("http://ollama:11434"), 504, "model_timeout"),
        (ProviderResourceError("http://ollama:11434 memory"), 503, "model_out_of_memory"),
        (ProviderUnavailableError("http://ollama:11434"), 503, "provider_unavailable"),
        (ProviderHTTPError("http://ollama:11434", status=500, detail="x"), 502, "provider_error"),
        (ProviderError("http://ollama:11434"), 502, "provider_error"),
    ],
)
def test_each_ai_failure_reaches_the_client_with_its_cause(
    logged_in: Callable[..., TestClient], provider: FakeProvider, error, status, code
) -> None:
    alice = logged_in("alice@example.com")
    provider.error = error
    response = post_chat(alice)
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert "11434" not in response.text


def test_missing_model_is_a_422_with_a_readable_message(
    logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    alice = logged_in("alice@example.com")
    provider.error = ModelNotAvailableError("El modelo «deepseek-r1:14b» no está descargado")
    response = post_chat(alice)
    assert response.status_code == 422 and "deepseek-r1:14b" in response.json()["detail"]


def test_chat_blocks_generated_api_key_before_returning_or_persisting_it(
    logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    alice = logged_in("output-guard@example.com")
    secret = "sk-" + "A" * 32
    provider.content = f"Tu clave es {secret}"

    response = post_chat(alice, "¿Cuál es mi clave?")
    body = response.json()
    conversation = alice.get(f"/api/conversations/{body['conversation_id']}").json()

    assert body["answer"] == OUTPUT_BLOCK_MESSAGE
    assert secret not in response.text
    assert conversation["messages"][-1]["content"] == OUTPUT_BLOCK_MESSAGE
