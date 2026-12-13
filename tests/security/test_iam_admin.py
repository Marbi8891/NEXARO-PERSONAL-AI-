"""Administración de IAM (ADR-0056): visibilidad sin secretos, recuperación asistida y límites."""

import json
from datetime import datetime, timedelta, timezone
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


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        iam_mfa_required_for_admins=True,
    )


def enroll(browser: TestClient) -> str:
    secret = browser.post("/api/auth/mfa/totp/setup", headers=HEADERS).json()["secret"]
    confirm = browser.post(
        "/api/auth/mfa/totp/confirm",
        json={"code": code_at(secret, current_step())},
        headers=HEADERS,
    )
    assert confirm.status_code == 200, confirm.text
    return secret


@pytest.fixture
def people(app: Any, client: TestClient, database: Database) -> dict[str, Any]:
    ids = {}
    with database.connect() as db:
        for email, role in (
            ("admin@example.com", "admin"),
            ("admin2@example.com", "admin"),
            ("u@example.com", "user"),
        ):
            ids[email] = create_user(db, email, PASSWORD, approved=True)
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, ids[email]))
    browsers = {}
    for email in ids:
        browser = TestClient(app)
        assert login(browser, email).status_code == 200
        browsers[email] = browser
    secrets = {e: enroll(b) for e, b in browsers.items() if e.startswith("admin")}
    secrets["u@example.com"] = enroll(browsers["u@example.com"])
    return {"ids": ids, "browsers": browsers, "secrets": secrets}


def test_user_list_shows_mfa_state_but_no_secrets(
    people: dict[str, Any], database: Database
) -> None:
    admin = people["browsers"]["admin@example.com"]
    body = admin.get("/api/admin/users").json()
    row = next(u for u in body["users"] if u["email"] == "u@example.com")
    assert (row["mfa"], row["totp"], row["passkeys"]) == (True, True, 0)
    assert row["active_sessions"] >= 1 and row["last_login_at"]
    blob = json.dumps(body)
    for forbidden in ("password_hash", "secret", "code_hash", "token", "public_key", "$argon2id$"):
        assert forbidden not in blob
    assert people["secrets"]["u@example.com"] not in blob


def test_iam_summary_counts(people: dict[str, Any]) -> None:
    admin = people["browsers"]["admin@example.com"]
    summary = admin.get("/api/admin/iam").json()
    assert summary["users"]["total"] == 3
    assert summary["users"]["admins"] == summary["users"]["admins_with_mfa"] == 2
    assert summary["without_mfa"] == 0 and summary["totp_users"] == 3
    assert summary["policy"]["mfa_required_for_admins"] is True
    assert summary["policy"]["totp_key_source"] == "file"
    assert people["browsers"]["u@example.com"].get("/api/admin/iam").status_code == 403


def test_admin_resets_another_users_mfa_with_reason_and_reauth(
    app: Any, people: dict[str, Any], database: Database
) -> None:
    admin = people["browsers"]["admin@example.com"]
    user_id = people["ids"]["u@example.com"]
    short = admin.post(
        f"/api/admin/users/{user_id}/mfa/reset", json={"reason": "porque"}, headers=HEADERS
    )
    assert short.status_code == 422  # motivo obligatorio (mínimo 10 caracteres)
    stale = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds")
    with database.connect() as db:
        db.execute(
            "UPDATE sessions SET reauth_at = ? WHERE user_id = ?",
            (stale, people["ids"]["admin@example.com"]),
        )
    reason = {"reason": "Perdió el móvil; identidad comprobada por videollamada"}
    refused = admin.post(f"/api/admin/users/{user_id}/mfa/reset", json=reason, headers=HEADERS)
    assert refused.json()["detail"]["code"] == "reauth_required"
    assert (
        admin.post("/api/auth/reauth", json={"password": PASSWORD}, headers=HEADERS).status_code
        == 200
    )
    done = admin.post(f"/api/admin/users/{user_id}/mfa/reset", json=reason, headers=HEADERS)
    assert done.status_code == 200 and done.json()["totp"] == 1
    assert (
        people["browsers"]["u@example.com"].get("/api/auth/me").status_code == 401
    )  # sesiones fuera
    fresh = TestClient(app)
    assert login(fresh, "u@example.com").json()["mfa"] == "ok"  # usuario sin MFA obligatorio
    with database.connect() as db:
        event = db.execute(
            "SELECT actor_user_id, target_id, details FROM audit_events"
            " WHERE action = 'admin.mfa_reset'"
        ).fetchone()
    assert event["actor_user_id"] == people["ids"]["admin@example.com"]
    assert event["target_id"] == user_id
    assert "videollamada" in event["details"]


def test_admin_cannot_reset_own_mfa(people: dict[str, Any]) -> None:
    admin = people["browsers"]["admin@example.com"]
    own = people["ids"]["admin@example.com"]
    response = admin.post(
        f"/api/admin/users/{own}/mfa/reset",
        json={"reason": "quiero quitarme el MFA"},
        headers=HEADERS,
    )
    assert response.status_code == 403
    assert admin.get("/api/auth/mfa").json()["totp"] is True


def test_reset_admin_must_enroll_again(app: Any, people: dict[str, Any]) -> None:
    admin = people["browsers"]["admin@example.com"]
    other = people["ids"]["admin2@example.com"]
    reason = {"reason": "Cambio de móvil del otro administrador"}
    assert (
        admin.post(f"/api/admin/users/{other}/mfa/reset", json=reason, headers=HEADERS).status_code
        == 200
    )
    fresh = TestClient(app)
    assert login(fresh, "admin2@example.com").json()["mfa"] == "enrollment_required"


def test_admin_sees_and_revokes_user_sessions(people: dict[str, Any], database: Database) -> None:
    admin = people["browsers"]["admin@example.com"]
    user_id = people["ids"]["u@example.com"]
    sessions = admin.get(f"/api/admin/users/{user_id}/sessions").json()["sessions"]
    assert sessions and "token_hash" not in sessions[0]
    revoked = admin.post(
        f"/api/admin/users/{user_id}/sessions/revoke",
        json={"reason": "Acceso sospechoso"},
        headers=HEADERS,
    )
    assert revoked.json()["revoked"] >= 1
    assert people["browsers"]["u@example.com"].get("/api/auth/me").status_code == 401
    assert "admin.sessions_revoke" in audit_actions(database)
    assert admin.get("/api/admin/users/no-existe/sessions").status_code == 404


def test_platform_mfa_policy_needs_reauth_and_applies(
    app: Any, people: dict[str, Any], database: Database, client: TestClient
) -> None:
    admin = people["browsers"]["admin@example.com"]
    with database.connect() as db:
        create_user(db, "nuevo@example.com", PASSWORD, approved=True)
    assert (
        admin.patch(
            "/api/admin/settings/mfa", json={"required_all": True}, headers=HEADERS
        ).status_code
        == 200
    )
    newbie = TestClient(app)
    assert login(newbie, "nuevo@example.com").json()["mfa"] == "enrollment_required"
    assert "admin.mfa_policy" in audit_actions(database)


def test_non_admins_cannot_use_iam_admin_routes(people: dict[str, Any]) -> None:
    user = people["browsers"]["u@example.com"]
    target = people["ids"]["admin@example.com"]
    assert user.get(f"/api/admin/users/{target}/sessions").status_code == 403
    assert (
        user.post(
            f"/api/admin/users/{target}/sessions/revoke", json={}, headers=HEADERS
        ).status_code
        == 403
    )
    assert (
        user.post(
            f"/api/admin/users/{target}/mfa/reset",
            json={"reason": "intento de escalada"},
            headers=HEADERS,
        ).status_code
        == 403
    )
    assert (
        user.patch(
            "/api/admin/settings/mfa", json={"required_all": False}, headers=HEADERS
        ).status_code
        == 403
    )


def test_admin_without_completed_mfa_cannot_administer(app: Any, people: dict[str, Any]) -> None:
    half = TestClient(app)
    assert login(half, "admin@example.com").json()["mfa"] == "mfa_required"
    user_id = people["ids"]["u@example.com"]
    assert half.get("/api/admin/users").status_code == 403
    assert (
        half.post(
            f"/api/admin/users/{user_id}/mfa/reset",
            json={"reason": "solo con la contraseña"},
            headers=HEADERS,
        ).status_code
        == 403
    )
