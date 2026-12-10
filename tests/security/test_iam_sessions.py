"""IAM fase 1 (ADR-0056): rehash, sesiones con dispositivo, inactividad, revocación y reauth."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from nexaro_core.security.passwords import legacy_scrypt_hash
from tests.conftest import HEADERS, PASSWORD, audit_actions, login

pytestmark = pytest.mark.security
CHROME_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537"
FIREFOX_ANDROID = "Mozilla/5.0 (Android 15; Mobile; rv:133.0) Gecko/133.0 Firefox/133.0"


def _login_ua(client: TestClient, email: str, ua: str) -> Any:
    return client.post(
        "/api/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={**HEADERS, "User-Agent": ua},
    )


def test_legacy_scrypt_hash_is_upgraded_to_argon2id_on_login(
    client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    user_id = add_user("a@example.com")
    with database.connect() as db:
        db.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (legacy_scrypt_hash(PASSWORD), user_id),
        )
    assert login(client, "a@example.com").status_code == 200
    with database.connect() as db:
        stored = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    assert stored["password_hash"].startswith("$argon2id$")
    client.post("/api/auth/logout", headers=HEADERS)
    assert login(client, "a@example.com").status_code == 200  # sigue entrando con la misma


def test_failed_login_does_not_rehash(
    client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    user_id = add_user("a@example.com")
    legacy = legacy_scrypt_hash(PASSWORD)
    with database.connect() as db:
        db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (legacy, user_id))
    assert login(client, "a@example.com", "otra-clave-incorrecta").status_code == 401
    with database.connect() as db:
        stored = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    assert stored["password_hash"] == legacy


def test_sessions_list_shows_device_and_marks_current(
    app: Any, client: TestClient, add_user: Callable[..., str]
) -> None:
    add_user("a@example.com")
    assert _login_ua(client, "a@example.com", CHROME_WIN).status_code == 200
    phone = TestClient(app)
    assert _login_ua(phone, "a@example.com", FIREFOX_ANDROID).status_code == 200

    sessions = client.get("/api/auth/sessions").json()["sessions"]
    assert len(sessions) == 2
    current = [s for s in sessions if s["current"]]
    assert len(current) == 1
    assert (current[0]["browser"], current[0]["os"]) == ("Chrome", "Windows")
    other = next(s for s in sessions if not s["current"])
    assert (other["browser"], other["os"]) == ("Firefox", "Android")
    assert "token" not in str(sessions).lower()


def test_revoking_another_own_session_logs_that_device_out(
    app: Any, client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    phone = TestClient(app)
    assert login(phone, "a@example.com").status_code == 200
    other_id = next(
        s["id"] for s in client.get("/api/auth/sessions").json()["sessions"] if not s["current"]
    )

    response = client.delete(f"/api/auth/sessions/{other_id}", headers=HEADERS)
    assert response.status_code == 200
    assert phone.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200
    assert "auth.session_revoke" in audit_actions(database)
    # Revocar dos veces no es un éxito silencioso.
    assert client.delete(f"/api/auth/sessions/{other_id}", headers=HEADERS).status_code == 404


def test_revoke_all_keeps_only_the_current_session(
    app: Any, client: TestClient, add_user: Callable[..., str]
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    others = [TestClient(app) for _ in range(3)]
    for other in others:
        assert login(other, "a@example.com").status_code == 200

    assert client.post("/api/auth/sessions/revoke-all", headers=HEADERS).json() == {"revoked": 3}
    assert all(o.get("/api/auth/me").status_code == 401 for o in others)
    assert client.get("/api/auth/me").status_code == 200


def test_session_mutations_require_allowed_origin(
    client: TestClient, add_user: Callable[..., str]
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    evil = {"Origin": "https://evil.test"}
    assert client.post("/api/auth/sessions/revoke-all", headers=evil).status_code == 403
    assert client.delete("/api/auth/sessions/x", headers=evil).status_code == 403
    assert (
        client.post("/api/auth/reauth", json={"password": PASSWORD}, headers=evil).status_code
        == 403
    )


def test_idle_session_expires(
    client: TestClient, add_user: Callable[..., str], database: Database, settings: Any
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    stale = datetime.now(timezone.utc) - timedelta(seconds=settings.iam_session_idle_timeout + 5)
    with database.connect() as db:
        db.execute("UPDATE sessions SET last_seen_at = ?", (stale.isoformat(timespec="seconds"),))
    assert client.get("/api/auth/me").status_code == 401


def test_activity_refreshes_last_seen_at_most_once_per_minute(
    client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    with database.connect() as db:
        first = db.execute("SELECT last_seen_at FROM sessions").fetchone()["last_seen_at"]
    for _ in range(3):
        assert client.get("/api/auth/me").status_code == 200
    with database.connect() as db:
        assert db.execute("SELECT last_seen_at FROM sessions").fetchone()["last_seen_at"] == first
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        db.execute("UPDATE sessions SET last_seen_at = ?", (old,))
    assert client.get("/api/auth/me").status_code == 200
    with database.connect() as db:
        assert db.execute("SELECT last_seen_at FROM sessions").fetchone()["last_seen_at"] > old


def test_new_device_is_audited_once(
    app: Any, client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    add_user("a@example.com")
    assert _login_ua(client, "a@example.com", CHROME_WIN).status_code == 200
    assert audit_actions(database).count("auth.new_device") == 1  # primer acceso de la cuenta
    again = TestClient(app)
    assert _login_ua(again, "a@example.com", CHROME_WIN).status_code == 200
    assert audit_actions(database).count("auth.new_device") == 1
    phone = TestClient(app)
    assert _login_ua(phone, "a@example.com", FIREFOX_ANDROID).status_code == 200
    assert audit_actions(database).count("auth.new_device") == 2


def test_reauth_checks_password_and_is_rate_limited(
    client: TestClient, add_user: Callable[..., str], settings: Any, database: Database
) -> None:
    add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    assert client.post("/api/auth/reauth", json={"password": PASSWORD}, headers=HEADERS).json()[
        "reauthenticated"
    ]
    for _ in range(settings.login_max_attempts):
        bad = client.post(
            "/api/auth/reauth", json={"password": "no-es-esta-clave"}, headers=HEADERS
        )
        assert bad.status_code == 403
    blocked = client.post("/api/auth/reauth", json={"password": PASSWORD}, headers=HEADERS)
    assert blocked.status_code == 429
    actions = audit_actions(database)
    assert actions.count("auth.reauth") == 1 + settings.login_max_attempts


def test_password_change_applies_the_policy(
    client: TestClient, add_user: Callable[..., str], database: Database
) -> None:
    user_id = add_user("a@example.com")
    assert login(client, "a@example.com").status_code == 200
    weak = client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "password1234"},
        headers=HEADERS,
    )
    assert weak.status_code == 400
    ok = client.post(
        "/api/auth/password",
        json={"current_password": PASSWORD, "new_password": "una frase nueva y larga"},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    with database.connect() as db:
        row = db.execute(
            "SELECT password_changed_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    assert row["password_changed_at"]
