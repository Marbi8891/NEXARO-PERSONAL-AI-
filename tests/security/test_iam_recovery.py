"""Recuperación de contraseña por correo (ADR-0056) con el envío a disco (modo desarrollo)."""

import re
import time
from collections.abc import Callable
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity import create_user
from nexaro_core.identity.totp import code_at, current_step
from tests.conftest import HEADERS, ORIGIN, PASSWORD, audit_actions, login

pytestmark = pytest.mark.security
NEW = "otra frase nueva y segura"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        iam_mail_backend="file",
        iam_public_base_url="http://localhost:8001",
        # Como en compose (tras la NAT todos comparten IP): así se ve el límite por cuenta.
        login_ip_max_attempts=50,
    )


@pytest.fixture
def user(client: TestClient, database: Database) -> str:
    with database.connect() as db:
        return create_user(db, "a@example.com", PASSWORD, approved=True)


def outbox(settings: Settings) -> list[Any]:
    folder = settings.mail_outbox
    if not folder.is_dir():
        return []
    return [
        message_from_bytes(p.read_bytes(), policy=policy.default)
        for p in sorted(folder.glob("*.eml"))
    ]


def forgot(client: TestClient, email: str) -> Any:
    return client.post("/api/auth/password/forgot", json={"email": email}, headers=HEADERS)


def token_from(message: Any) -> str:
    match = re.search(r"#/reset/([A-Za-z0-9_-]+)", message.get_content())
    assert match, message.get_content()
    return match.group(1)


def reset(client: TestClient, token: str, password: str = NEW) -> Any:
    return client.post(
        "/api/auth/password/reset",
        json={"token": token, "new_password": password},
        headers=HEADERS,
    )


def test_unknown_and_known_emails_get_the_same_answer(
    client: TestClient, user: str, settings: Settings
) -> None:
    known = forgot(client, "a@example.com")
    unknown = forgot(client, "nadie@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    mails = outbox(settings)
    assert [m["To"] for m in mails] == ["a@example.com"]  # solo a la cuenta que existe


def test_full_reset_flow_revokes_sessions_and_token_is_single_use(
    app: Any, client: TestClient, user: str, settings: Settings, database: Database
) -> None:
    other = TestClient(app)
    assert login(other, "a@example.com").status_code == 200
    forgot(client, "a@example.com")
    token = token_from(outbox(settings)[0])
    with database.connect() as db:
        stored = db.execute("SELECT token_hash FROM password_reset_tokens").fetchone()
    assert token not in stored["token_hash"]  # solo el hash

    assert reset(client, token).status_code == 200
    assert other.get("/api/auth/me").status_code == 401  # sesiones anteriores revocadas
    assert login(TestClient(app), "a@example.com", NEW).status_code == 200
    assert login(TestClient(app), "a@example.com", PASSWORD).status_code == 401
    assert reset(client, token, "una tercera frase distinta").status_code == 400  # un solo uso
    subjects = [m["Subject"] for m in outbox(settings)]
    assert "NEXARO · Tu contraseña se ha restablecido" in subjects
    assert {"auth.password_reset_request", "auth.password_reset"} <= set(audit_actions(database))


def test_expired_token_is_rejected(
    client: TestClient, user: str, settings: Settings, database: Database
) -> None:
    forgot(client, "a@example.com")
    token = token_from(outbox(settings)[0])
    past = int(time.time()) - 10
    with database.connect() as db:
        db.execute(
            "UPDATE password_reset_tokens SET created_at = ?, expires_at = ?", (past - 900, past)
        )
    assert reset(client, token).status_code == 400


def test_a_new_request_invalidates_the_previous_link(
    client: TestClient, user: str, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    forgot(client, "a@example.com")
    forgot(client, "a@example.com")
    first, second = (token_from(m) for m in outbox(settings))
    assert reset(client, first).status_code == 400
    assert reset(client, second).status_code == 200


def test_weak_password_keeps_the_token_valid(
    client: TestClient, user: str, settings: Settings
) -> None:
    forgot(client, "a@example.com")
    token = token_from(outbox(settings)[0])
    assert reset(client, token, "password1234").status_code == 400
    assert reset(client, token).status_code == 200


def test_reset_does_not_remove_mfa(
    app: Any, client: TestClient, user: str, settings: Settings
) -> None:
    browser = TestClient(app)
    assert login(browser, "a@example.com").status_code == 200
    secret = browser.post("/api/auth/mfa/totp/setup", headers=HEADERS).json()["secret"]
    browser.post(
        "/api/auth/mfa/totp/confirm",
        json={"code": code_at(secret, current_step())},
        headers=HEADERS,
    )
    forgot(client, "a@example.com")
    token = token_from(next(m for m in outbox(settings) if "Restablecer" in m["Subject"]))
    assert reset(client, token).status_code == 200
    fresh = TestClient(app)
    assert login(fresh, "a@example.com", NEW).json()["mfa"] == "mfa_required"


def test_requests_are_rate_limited_without_revealing_the_account(
    client: TestClient, user: str, settings: Settings
) -> None:
    for _ in range(settings.login_max_attempts + 3):
        assert forgot(client, "a@example.com").status_code == 202
    assert len(outbox(settings)) == settings.login_max_attempts  # no se inunda el buzón


def test_invalid_tokens_are_rate_limited_by_ip(client: TestClient, settings: Settings) -> None:
    for _ in range(settings.login_ip_max_attempts or settings.login_max_attempts):
        assert reset(client, "x" * 43).status_code == 400
    assert reset(client, "x" * 43).status_code == 429


def test_inactive_accounts_get_no_link(
    client: TestClient, user: str, settings: Settings, database: Database
) -> None:
    with database.connect() as db:
        db.execute("UPDATE users SET is_active = 0")
    assert forgot(client, "a@example.com").status_code == 202
    assert outbox(settings) == []


def test_routes_require_origin(client: TestClient) -> None:
    evil = {"Origin": "https://evil.test"}
    assert (
        client.post("/api/auth/password/forgot", json={"email": "a@x.es"}, headers=evil).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/password/reset", json={"token": "x" * 43, "new_password": NEW}, headers=evil
        ).status_code
        == 403
    )


def test_with_mail_disabled_nothing_is_sent_but_the_answer_is_the_same(
    tmp_path: Path, make_client: Callable[..., TestClient] | None = None
) -> None:
    from nexaro_api.main import create_app

    settings = Settings(
        database_path=tmp_path / "off.db",
        frontend_path=tmp_path / "x",
        allowed_origins=frozenset({ORIGIN}),
    )
    with TestClient(create_app(settings, chat_provider=None)) as off:
        with Database(settings.database_path).connect() as db:
            create_user(db, "a@example.com", PASSWORD, approved=True)
        response = forgot(off, "a@example.com")
        assert response.status_code == 202
        assert "Si existe una cuenta" in response.json()["message"]
    assert not settings.mail_outbox.exists()
