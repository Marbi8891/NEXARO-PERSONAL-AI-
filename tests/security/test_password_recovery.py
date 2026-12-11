"""Recuperación de contraseña: tokens opacos, caducidad y revocación de sesiones."""

import hashlib
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.identity import create_password_reset_token, reset_password_with_token
from tests.conftest import HEADERS, PASSWORD, login

pytestmark = pytest.mark.security

NEW_PASSWORD = "new-password"


def test_token_is_hashed_single_use_and_revokes_all_sessions(
    client: TestClient,
    app,
    database,
    add_user: Callable[..., str],
) -> None:
    user_id = add_user("reset@example.com")
    assert login(client, "reset@example.com").status_code == 200
    other = TestClient(app)
    assert login(other, "reset@example.com").status_code == 200

    with database.connect() as db:
        raw_token = create_password_reset_token(db, user_id)
        stored = db.execute(
            "SELECT token_hash FROM password_reset_tokens WHERE user_id = ?", (user_id,)
        ).fetchone()["token_hash"]
    assert raw_token not in stored
    assert stored == hashlib.sha256(raw_token.encode()).hexdigest()

    with database.connect() as db:
        assert reset_password_with_token(db, raw_token, NEW_PASSWORD) is True
    assert client.get("/api/auth/me").status_code == 401
    assert other.get("/api/auth/me").status_code == 401

    with database.connect() as db:
        assert reset_password_with_token(db, raw_token, "another-valid-password-2026") is False
    fresh = TestClient(app)
    assert login(fresh, "reset@example.com", PASSWORD).status_code == 401
    assert login(fresh, "reset@example.com", NEW_PASSWORD).status_code == 200


def test_expired_token_is_rejected(
    client: TestClient, database, add_user: Callable[..., str]
) -> None:
    from datetime import datetime, timedelta, timezone

    user_id = add_user("expired@example.com")
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    with database.connect() as db:
        token = create_password_reset_token(db, user_id, now=now)
    with database.connect() as db:
        assert (
            reset_password_with_token(db, token, NEW_PASSWORD, now=now + timedelta(minutes=16))
            is False
        )


def test_forgot_password_is_non_enumerating_and_sends_only_for_active_users(
    client: TestClient,
    app,
    settings: Settings,
    add_user: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    add_user("known@example.com")
    add_user("inactive@example.com", active=False)
    add_user("pending@example.com", approved=False)
    configured = settings.model_copy(
        update={
            "smtp_host": "smtp.example.test",
            "smtp_from_email": "no-reply@example.test",
            "app_base_url": "https://nexaro.example.test",
        }
    )
    app.state.ctx = replace(app.state.ctx, settings=configured)
    sent: list[tuple[str, str]] = []

    def fake_send(_settings: Settings, recipient: str, url: str) -> None:
        sent.append((recipient, url))

    monkeypatch.setattr("nexaro_api.routers.auth.send_password_reset_email", fake_send)
    known = client.post(
        "/api/auth/password/forgot", json={"email": "known@example.com"}, headers=HEADERS
    )
    unknown = client.post(
        "/api/auth/password/forgot", json={"email": "missing@example.com"}, headers=HEADERS
    )
    inactive = client.post(
        "/api/auth/password/forgot", json={"email": "inactive@example.com"}, headers=HEADERS
    )
    pending = client.post(
        "/api/auth/password/forgot", json={"email": "pending@example.com"}, headers=HEADERS
    )

    assert all(response.status_code == 200 for response in (known, unknown, inactive, pending))
    assert known.json() == unknown.json() == inactive.json() == pending.json()
    assert len(sent) == 1 and sent[0][0] == "known@example.com"
    fragment = urlsplit(sent[0][1]).fragment
    token = fragment.split("token=", 1)[1]
    with app.state.ctx.database.connect() as db:
        row = db.execute("SELECT token_hash FROM password_reset_tokens").fetchone()
    assert row["token_hash"] == hashlib.sha256(token.encode()).hexdigest()


def test_reset_endpoint_rejects_replayed_token(
    client: TestClient, add_user: Callable[..., str], database
) -> None:
    user_id = add_user("replay@example.com")
    with database.connect() as db:
        token = create_password_reset_token(db, user_id)
    body = {"token": token, "new_password": NEW_PASSWORD}
    first = client.post("/api/auth/password/reset", json=body, headers=HEADERS)
    second = client.post("/api/auth/password/reset", json=body, headers=HEADERS)
    assert first.status_code == 200
    assert second.status_code == 400
