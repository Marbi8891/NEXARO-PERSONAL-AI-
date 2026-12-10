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
