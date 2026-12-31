"""MFA de extremo a extremo (ADR-0056), con la política real: MFA obligatorio para administradores.

Lo que se comprueba es lo que haría un atacante que solo tiene la contraseña: no pasa de las rutas
de MFA, no puede sustituir el TOTP, no puede reutilizar códigos y no ve secretos.
"""

import json
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity import create_user
from nexaro_core.identity.totp import code_at, current_step
from tests.conftest import HEADERS, ORIGIN, PASSWORD, audit_actions, login

pytestmark = pytest.mark.security
PROTECTED = "/api/projects"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        iam_mfa_required_for_admins=True,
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


def enroll(browser: TestClient) -> tuple[str, list[str]]:
    """Da de alta TOTP y devuelve (secreto, códigos de recuperación)."""
    setup = browser.post("/api/auth/mfa/totp/setup", headers=HEADERS)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    code = code_at(secret, current_step())
    confirm = browser.post("/api/auth/mfa/totp/confirm", json={"code": code}, headers=HEADERS)
    assert confirm.status_code == 200, confirm.text
    return secret, confirm.json()["recovery_codes"]


def next_code(secret: str) -> str:
    """Código del paso siguiente: válido (ventana +1) y distinto del último usado."""
    return code_at(secret, current_step() + 1)


def test_user_without_mfa_is_not_bothered(make_user: Callable[..., TestClient]) -> None:
    user = make_user("u@example.com")
    assert user.get("/api/auth/me").json()["mfa"] == "ok"
    assert user.get(PROTECTED).status_code == 200


def test_admin_without_mfa_can_only_enroll(make_user: Callable[..., TestClient]) -> None:
    admin = make_user("admin@example.com", role="admin")
    me = admin.get("/api/auth/me").json()
    assert me["mfa"] == "enrollment_required"
    blocked = admin.get(PROTECTED)
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "enrollment_required"
    assert admin.get("/api/admin/users").status_code == 403
    assert admin.get("/api/auth/sessions").status_code == 403

    _, codes = enroll(admin)
    assert len(codes) == 10 and len(set(codes)) == 10
    assert admin.get(PROTECTED).status_code == 200
    assert admin.get("/api/admin/users").status_code == 200
    assert admin.get("/api/auth/me").json()["aal"] == 2


def test_enrollment_rotates_the_session_token(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    admin = make_user("admin@example.com", role="admin")
    old_token = admin.cookies.get("nexaro_session")
    enroll(admin)
    new_token = admin.cookies.get("nexaro_session")
    assert new_token and new_token != old_token
    stolen = TestClient(app)
    stolen.cookies.set("nexaro_session", old_token)
    assert stolen.get("/api/auth/me").status_code == 401


def test_login_with_totp_requires_the_second_step(
    app: Any, make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    secret, _ = enroll(user)
    again = TestClient(app)
    response = login(again, "u@example.com")
    assert response.json()["mfa"] == "mfa_required"
    assert again.get(PROTECTED).json()["detail"]["code"] == "mfa_required"

    assert (
        again.post("/api/auth/mfa/verify", json={"code": "000000"}, headers=HEADERS).status_code
        == 401
    )
    ok = again.post("/api/auth/mfa/verify", json={"code": next_code(secret)}, headers=HEADERS)
    assert ok.status_code == 200
    assert again.get(PROTECTED).status_code == 200
    assert {"mfa.verify", "mfa.totp_enabled"} <= set(audit_actions(database))


def test_a_totp_code_cannot_be_used_twice(app: Any, make_user: Callable[..., TestClient]) -> None:
    user = make_user("u@example.com")
    secret, _ = enroll(user)
    code = next_code(secret)
    first, second = TestClient(app), TestClient(app)
    for browser in (first, second):
        assert login(browser, "u@example.com").status_code == 200
    assert (
        first.post("/api/auth/mfa/verify", json={"code": code}, headers=HEADERS).status_code == 200
    )
    replay = second.post("/api/auth/mfa/verify", json={"code": code}, headers=HEADERS)
    assert replay.status_code == 401


def test_recovery_codes_are_single_use(app: Any, make_user: Callable[..., TestClient]) -> None:
    user = make_user("u@example.com")
    _, codes = enroll(user)
    first, second = TestClient(app), TestClient(app)
    for browser in (first, second):
        assert login(browser, "u@example.com").status_code == 200
    used = first.post("/api/auth/mfa/recovery", json={"code": codes[0].lower()}, headers=HEADERS)
    assert used.status_code == 200
    assert used.json()["recovery_codes_remaining"] == 9
    assert first.get(PROTECTED).status_code == 200
    reuse = second.post("/api/auth/mfa/recovery", json={"code": codes[0]}, headers=HEADERS)
    assert reuse.status_code == 401
    assert second.get(PROTECTED).status_code == 403


def test_second_factor_attempts_are_rate_limited(
    app: Any, make_user: Callable[..., TestClient], settings: Settings, database: Database
) -> None:
    user = make_user("u@example.com")
    secret, _ = enroll(user)
    attacker = TestClient(app)
    assert login(attacker, "u@example.com").status_code == 200
    for _ in range(settings.login_max_attempts):
        attacker.post("/api/auth/mfa/verify", json={"code": "123456"}, headers=HEADERS)
    blocked = attacker.post(
        "/api/auth/mfa/verify", json={"code": next_code(secret)}, headers=HEADERS
    )
    assert blocked.status_code == 429
    assert "mfa.lockout" in audit_actions(database)


def test_password_alone_cannot_replace_the_totp(
    app: Any, make_user: Callable[..., TestClient]
) -> None:
    user = make_user("u@example.com")
    enroll(user)
    attacker = TestClient(app)
    assert login(attacker, "u@example.com").status_code == 200
    assert attacker.post("/api/auth/mfa/totp/setup", headers=HEADERS).status_code == 403
    assert (
        attacker.post(
            "/api/auth/mfa/disable", json={"password": PASSWORD, "code": "123456"}, headers=HEADERS
        ).status_code
        == 403
    )
    assert attacker.post("/api/auth/mfa/recovery-codes", headers=HEADERS).status_code == 403


def test_an_admin_cannot_remove_the_last_factor(make_user: Callable[..., TestClient]) -> None:
    admin = make_user("admin@example.com", role="admin")
    secret, _ = enroll(admin)
    refused = admin.post(
        "/api/auth/mfa/disable",
        json={"password": PASSWORD, "code": next_code(secret)},
        headers=HEADERS,
    )
    assert refused.status_code == 409
    assert admin.get("/api/auth/mfa").json()["totp"] is True


def test_user_disables_totp_with_password_and_code(
    app: Any, make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    secret, _ = enroll(user)
    wrong = user.post(
        "/api/auth/mfa/disable",
        json={"password": "otra-clave-incorrecta", "code": next_code(secret)},
        headers=HEADERS,
    )
    assert wrong.status_code == 403
    ok = user.post(
        "/api/auth/mfa/disable",
        json={"password": PASSWORD, "code": next_code(secret)},
        headers=HEADERS,
    )
    assert ok.status_code == 200
    status = user.get("/api/auth/mfa").json()
    assert (status["totp"], status["recovery_codes_remaining"]) == (False, 0)
    fresh = TestClient(app)
    assert login(fresh, "u@example.com").json()["mfa"] == "ok"
    assert "mfa.totp_disabled" in audit_actions(database)


def test_regenerating_codes_needs_recent_reauth_and_invalidates_old_ones(
    app: Any, make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    _, old_codes = enroll(user)
    stale = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    with database.connect() as db:
        db.execute("UPDATE sessions SET reauth_at = ?", (stale,))
    refused = user.post("/api/auth/mfa/recovery-codes", headers=HEADERS)
    assert refused.status_code == 403
    assert refused.json()["detail"]["code"] == "reauth_required"

    assert (
        user.post("/api/auth/reauth", json={"password": PASSWORD}, headers=HEADERS).status_code
        == 200
    )
    new_codes = user.post("/api/auth/mfa/recovery-codes", headers=HEADERS).json()["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(old_codes)
    other = TestClient(app)
    assert login(other, "u@example.com").status_code == 200
    assert (
        other.post(
            "/api/auth/mfa/recovery", json={"code": old_codes[1]}, headers=HEADERS
        ).status_code
        == 401
    )
    assert (
        other.post(
            "/api/auth/mfa/recovery", json={"code": new_codes[1]}, headers=HEADERS
        ).status_code
        == 200
    )


def test_platform_wide_requirement_applies_to_users(
    make_user: Callable[..., TestClient], database: Database
) -> None:
    user = make_user("u@example.com")
    with database.connect() as db:
        db.execute("UPDATE app_settings SET value = '1' WHERE key = 'mfa_required_all'")
    assert user.get(PROTECTED).json()["detail"]["code"] == "enrollment_required"
    enroll(user)
    assert user.get(PROTECTED).status_code == 200


def test_secrets_are_encrypted_and_never_audited(
    make_user: Callable[..., TestClient], database: Database, settings: Settings
) -> None:
    user = make_user("u@example.com")
    secret, codes = enroll(user)
    with database.connect() as db:
        stored = db.execute("SELECT secret_enc FROM user_totp").fetchone()["secret_enc"]
        hashes = [r["code_hash"] for r in db.execute("SELECT code_hash FROM recovery_codes")]
        details = [r["details"] or "" for r in db.execute("SELECT details FROM audit_events")]
    assert secret not in stored and stored.startswith("v1:")
    assert all(c.replace("-", "") not in "".join(hashes) for c in codes)
    blob = json.dumps(details)
    assert secret not in blob and not any(c in blob for c in codes)
    assert settings.totp_key_path.is_file()  # sin variable: archivo de clave (desarrollo)
    assert "secret" not in user.get("/api/auth/mfa").json()


def test_mfa_routes_need_a_session_and_origin(
    client: TestClient, make_user: Callable[..., TestClient]
) -> None:
    assert client.get("/api/auth/mfa").status_code == 401
    assert (
        client.post("/api/auth/mfa/verify", json={"code": "1"}, headers=HEADERS).status_code == 401
    )
    user = make_user("u@example.com")
    evil = {"Origin": "https://evil.test"}
    for path in ("totp/setup", "verify", "recovery", "recovery-codes"):
        assert (
            user.post(f"/api/auth/mfa/{path}", json={"code": "1"}, headers=evil).status_code == 403
        )


@pytest.fixture
def env_key_app(tmp_path: Path) -> Iterator[TestClient]:
    import base64
    import os

    settings = Settings(
        database_path=tmp_path / "k.db",
        frontend_path=tmp_path / "x",
        allowed_origins=frozenset({ORIGIN}),
        iam_totp_encryption_key=base64.b64encode(os.urandom(32)).decode(),
    )
    with TestClient(create_app(settings, chat_provider=None)) as client:
        yield client


def test_with_env_key_no_key_file_is_written(env_key_app: TestClient, tmp_path: Path) -> None:
    database = Database(tmp_path / "k.db")
    with database.connect() as db:
        create_user(db, "u@example.com", PASSWORD, approved=True)
    assert login(env_key_app, "u@example.com").status_code == 200
    enroll(env_key_app)
    assert not (tmp_path / "iam-totp.key").exists()


def test_lost_totp_key_is_explained_and_recoverable(
    make_user: Callable[..., TestClient], settings: Settings, database: Database, app: Any
) -> None:
    """Restaurar solo la base (sin la clave) no puede dar un 500 ni dejar a nadie sin salida."""
    user = make_user("u@example.com")
    secret, codes = enroll(user)
    settings.totp_key_path.unlink()
    with TestClient(create_app(settings, chat_provider=app.state.ctx.provider)) as restored:
        assert login(restored, "u@example.com").status_code == 200
        for _ in range(settings.login_max_attempts + 1):  # no gasta los intentos del usuario
            answer = restored.post(
                "/api/auth/mfa/verify", json={"code": next_code(secret)}, headers=HEADERS
            )
            assert answer.status_code == 503 and "código de recuperación" in answer.json()["detail"]
        assert restored.get(PROTECTED).status_code == 403, "la clave perdida no salta el MFA"

        def post(path: str, body: dict[str, str]) -> int:
            return restored.post(f"/api/auth/mfa/{path}", json=body, headers=HEADERS).status_code

        assert post("recovery", {"code": codes[0]}) == 200
        assert post("disable", {"password": PASSWORD, "code": "000000"}) == 403
        assert post("disable", {"password": PASSWORD, "code": codes[1]}) == 200
        enroll(restored)  # vuelve a darse de alta con la clave nueva
    with database.connect() as db:
        details = [r["details"] for r in db.execute("SELECT details FROM audit_events")]
    assert any("key_mismatch" in (d or "") for d in details)
