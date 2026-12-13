"""Passkeys (ADR-0056) con un autenticador por software que firma de verdad."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity import create_user
from tests.conftest import HEADERS, ORIGIN, PASSWORD, audit_actions, login
from tests.webauthn_authenticator import SoftAuthenticator

pytestmark = pytest.mark.security
PROTECTED = "/api/projects"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        iam_mfa_required_for_admins=True,
        iam_webauthn_rp_id="localhost",
        iam_webauthn_origin=frozenset({"http://localhost:8001"}),
    )


@pytest.fixture
def make_user(app: Any, client: TestClient, database: Database) -> Callable[..., TestClient]:
    def _make(email: str, role: str = "user") -> TestClient:
        with database.connect() as db:
            user_id = create_user(db, email, PASSWORD, approved=True)
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        browser = TestClient(app)
        assert login(browser, email).status_code == 200
        return browser

    return _make


def register(browser: TestClient, device: SoftAuthenticator, name: str = "Portátil") -> Any:
    start = browser.post("/api/auth/passkeys/register/options", headers=HEADERS)
    assert start.status_code == 200, start.text
    body = start.json()
    options = body["options"]
    assert options["authenticatorSelection"]["userVerification"] == "required"
    assert options["authenticatorSelection"]["residentKey"] == "required"
    return browser.post(
        "/api/auth/passkeys/register",
        json={
            "challenge_id": body["challenge_id"],
            "credential": device.create(options),
            "name": name,
        },
        headers=HEADERS,
    )


def authenticate(browser: TestClient, device: SoftAuthenticator, **tamper: Any) -> Any:
    start = browser.post("/api/auth/passkeys/authenticate/options", headers=HEADERS)
    assert start.status_code == 200, start.text
    body = start.json()
    return browser.post(
        "/api/auth/passkeys/authenticate",
        json={
            "challenge_id": body["challenge_id"],
            "credential": device.get(body["options"], **tamper),
        },
        headers=HEADERS,
    )


def test_admin_can_satisfy_mandatory_mfa_with_a_passkey(
    make_user: Callable[..., TestClient], database: Database
) -> None:
    admin = make_user("admin@example.com", role="admin")
    assert admin.get(PROTECTED).status_code == 403
    response = register(admin, SoftAuthenticator())
    assert response.status_code == 200, response.text
    assert len(response.json()["recovery_codes"]) == 10
    assert admin.get(PROTECTED).status_code == 200
    passkeys = admin.get("/api/auth/passkeys").json()["passkeys"]
    assert [p["name"] for p in passkeys] == ["Portátil"]
    assert "public_key" not in passkeys[0]
    assert "passkey.registered" in audit_actions(database)


def test_passkey_as_second_factor_after_password(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    browser = TestClient(app)
    assert login(browser, "u@example.com").json()["mfa"] == "mfa_required"
    assert authenticate(browser, device).status_code == 200
    assert browser.get(PROTECTED).status_code == 200


def test_passwordless_login_creates_a_full_session(
    app: Any, make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    browser = TestClient(app)
    response = authenticate(browser, device)
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email"] == "u@example.com"
    me = browser.get("/api/auth/me").json()
    assert (me["mfa"], me["aal"]) == ("ok", 2)
    with database.connect() as db:
        methods = {r["auth_method"] for r in db.execute("SELECT auth_method FROM sessions")}
    assert "passkey" in methods


@pytest.mark.parametrize(
    "tamper",
    [
        {"origin": "https://nexaro-login.evil.test"},  # phishing: otro origen
        {"rp_id": "evil.test"},  # otro RP ID
        {"uv": False},  # sin verificación de usuario
    ],
)
def test_assertions_from_the_wrong_origin_or_without_uv_are_rejected(
    app: Any, make_user: Callable[..., TestClient], tamper: dict[str, Any]
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    assert authenticate(TestClient(app), device, **tamper).status_code == 401


def test_registration_from_another_origin_is_rejected(make_user: Callable[..., TestClient]) -> None:
    user = make_user("u@example.com")
    start = user.post("/api/auth/passkeys/register/options", headers=HEADERS).json()
    credential = SoftAuthenticator().create(start["options"], origin="https://evil.test")
    response = user.post(
        "/api/auth/passkeys/register",
        json={"challenge_id": start["challenge_id"], "credential": credential},
        headers=HEADERS,
    )
    assert response.status_code == 400
    assert user.get("/api/auth/passkeys").json()["passkeys"] == []


def test_challenges_are_single_use(app: Any, make_user: Callable[..., TestClient]) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    browser = TestClient(app)
    start = browser.post("/api/auth/passkeys/authenticate/options", headers=HEADERS).json()
    assertion = device.get(start["options"])
    payload = {"challenge_id": start["challenge_id"], "credential": assertion}
    assert (
        browser.post("/api/auth/passkeys/authenticate", json=payload, headers=HEADERS).status_code
        == 200
    )
    replay = TestClient(app)
    assert (
        replay.post("/api/auth/passkeys/authenticate", json=payload, headers=HEADERS).status_code
        == 401
    )


def test_expired_challenge_is_rejected(
    app: Any, make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    browser = TestClient(app)
    start = browser.post("/api/auth/passkeys/authenticate/options", headers=HEADERS).json()
    with database.connect() as db:
        db.execute("UPDATE webauthn_challenges SET created_at = 1, expires_at = 2")
    response = browser.post(
        "/api/auth/passkeys/authenticate",
        json={"challenge_id": start["challenge_id"], "credential": device.get(start["options"])},
        headers=HEADERS,
    )
    assert response.status_code == 401


def test_cloned_authenticator_with_old_counter_is_rejected(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    assert authenticate(TestClient(app), device, counter=5).status_code == 200
    assert authenticate(TestClient(app), device, counter=3).status_code == 401


def test_another_users_passkey_cannot_be_the_second_factor(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    alice = make_user("alice@example.com")
    bob_device = SoftAuthenticator()
    alice_device = SoftAuthenticator()
    assert register(alice, alice_device).status_code == 200
    bob = make_user("bob@example.com")
    assert register(bob, bob_device).status_code == 200
    browser = TestClient(app)
    assert login(browser, "alice@example.com").json()["mfa"] == "mfa_required"
    # Las opciones solo incluyen las passkeys de Alice; la de Bob no vale aunque firme bien.
    start = browser.post("/api/auth/passkeys/authenticate/options", headers=HEADERS).json()
    allowed = {c["id"] for c in start["options"]["allowCredentials"]}
    assert allowed and all(a.rstrip("=") != bob_device.get(start["options"])["id"] for a in allowed)
    response = browser.post(
        "/api/auth/passkeys/authenticate",
        json={
            "challenge_id": start["challenge_id"],
            "credential": bob_device.get(start["options"]),
        },
        headers=HEADERS,
    )
    assert response.status_code == 401
    assert browser.get(PROTECTED).status_code == 403


def test_removing_requires_reauth_and_keeps_admins_protected(
    make_user: Callable[..., TestClient], database: Database
) -> None:
    admin = make_user("admin@example.com", role="admin")
    assert register(admin, SoftAuthenticator()).status_code == 200
    passkey_id = admin.get("/api/auth/passkeys").json()["passkeys"][0]["id"]
    assert admin.delete(f"/api/auth/passkeys/{passkey_id}", headers=HEADERS).status_code == 409
    second = register(admin, SoftAuthenticator(), name="Móvil")
    assert second.status_code == 200
    stale = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    with database.connect() as db:
        db.execute("UPDATE sessions SET reauth_at = ?", (stale,))
    refused = admin.delete(f"/api/auth/passkeys/{passkey_id}", headers=HEADERS)
    assert refused.json()["detail"]["code"] == "reauth_required"
    assert (
        admin.post("/api/auth/reauth", json={"password": PASSWORD}, headers=HEADERS).status_code
        == 200
    )
    assert admin.delete(f"/api/auth/passkeys/{passkey_id}", headers=HEADERS).status_code == 200
    assert "passkey.removed" in audit_actions(database)


def test_cannot_delete_someone_elses_passkey(make_user: Callable[..., TestClient]) -> None:
    alice = make_user("alice@example.com")
    bob = make_user("bob@example.com")
    assert register(bob, SoftAuthenticator()).status_code == 200
    bob_passkey = bob.get("/api/auth/passkeys").json()["passkeys"][0]["id"]
    assert alice.delete(f"/api/auth/passkeys/{bob_passkey}", headers=HEADERS).status_code == 404
    assert len(bob.get("/api/auth/passkeys").json()["passkeys"]) == 1


def test_password_alone_cannot_register_a_passkey_when_mfa_is_pending(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    user = make_user("u@example.com")
    assert register(user, SoftAuthenticator()).status_code == 200
    attacker = TestClient(app)
    assert login(attacker, "u@example.com").json()["mfa"] == "mfa_required"
    assert attacker.post("/api/auth/passkeys/register/options", headers=HEADERS).status_code == 403


def test_failed_passkey_attempts_are_rate_limited(
    app: Any, make_user: Callable[..., TestClient], settings: Settings
) -> None:
    user = make_user("u@example.com")
    device = SoftAuthenticator()
    assert register(user, device).status_code == 200
    attacker = TestClient(app)
    for _ in range(settings.login_max_attempts):
        assert authenticate(attacker, device, origin="https://evil.test").status_code == 401
    assert (
        attacker.post("/api/auth/passkeys/authenticate/options", headers=HEADERS).status_code == 429
    )
