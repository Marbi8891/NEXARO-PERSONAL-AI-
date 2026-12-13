"""Aislamiento de IAM entre usuarios (ADR-0056): nadie ve ni toca sesiones ajenas."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.conftest import HEADERS

pytestmark = pytest.mark.security


def test_cannot_list_or_revoke_someone_elses_session(
    logged_in: Callable[..., TestClient],
) -> None:
    alice = logged_in("alice@example.com")
    bob = logged_in("bob@example.com")
    bob_session = bob.get("/api/auth/sessions").json()["sessions"][0]["id"]

    alice_ids = {s["id"] for s in alice.get("/api/auth/sessions").json()["sessions"]}
    assert bob_session not in alice_ids

    response = alice.delete(f"/api/auth/sessions/{bob_session}", headers=HEADERS)
    assert response.status_code == 404  # igual que una sesión inexistente
    assert bob.get("/api/auth/me").status_code == 200


def test_revoke_all_only_affects_the_caller(logged_in: Callable[..., TestClient]) -> None:
    alice = logged_in("alice@example.com")
    bob = logged_in("bob@example.com")
    assert alice.post("/api/auth/sessions/revoke-all", headers=HEADERS).status_code == 200
    assert bob.get("/api/auth/me").status_code == 200


def test_session_endpoints_require_a_session(client: TestClient) -> None:
    assert client.get("/api/auth/sessions").status_code == 401
    assert client.delete("/api/auth/sessions/x", headers=HEADERS).status_code == 401
    assert client.post("/api/auth/sessions/revoke-all", headers=HEADERS).status_code == 401
    assert (
        client.post("/api/auth/reauth", json={"password": "x"}, headers=HEADERS).status_code == 401
    )


def test_security_history_shows_only_the_own_account(
    client: TestClient, logged_in: Callable[..., TestClient]
) -> None:
    alice = logged_in("alice@example.com")
    bob = logged_in("bob@example.com")
    # Intento fallido contra la cuenta de Alice (sin sesión): aparece en su historial.
    client.post(
        "/api/auth/login",
        json={"email": "ALICE@example.com", "password": "no-es-la-clave"},
        headers=HEADERS,
    )
    alice_events = alice.get("/api/auth/security/events").json()["events"]
    bob_events = bob.get("/api/auth/security/events").json()["events"]
    alice_logins = [e for e in alice_events if e["action"] == "auth.login"]
    assert {e["outcome"] for e in alice_logins} == {"success", "failure"}
    assert all(e["outcome"] == "success" for e in bob_events if e["action"] == "auth.login")
    assert all(
        set(e) == {"id", "occurred_at", "action", "outcome", "ip", "by_admin"} for e in alice_events
    )
    assert client.get("/api/auth/security/events").status_code == 401
