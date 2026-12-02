"""Emparejamiento y revocación de credenciales de NEXARO IDE."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import HEADERS

Factory = Callable[..., TestClient]
DESKTOP_HEADERS = {"X-NEXARO-Desktop": "1"}


def test_device_pairing_requires_explicit_web_approval_and_is_revocable(
    logged_in: Factory, app: object
) -> None:
    web = logged_in("desktop-owner@example.com")
    electron = TestClient(app)

    started = electron.post(
        "/api/desktop/pairings",
        json={"device_name": "ThinkPad T490"},
        headers=DESKTOP_HEADERS,
    )
    assert started.status_code == 201, started.text
    pairing = started.json()
    assert len(pairing["approval_token"]) >= 40
    assert "user_code" not in pairing
    assert pairing["verifier"]
    assert electron.get("/api/desktop/me").status_code == 401

    inspected = web.post(
        "/api/desktop/pairings/inspect",
        json={"approval_token": pairing["approval_token"]},
        headers=HEADERS,
    )
    assert inspected.status_code == 200, inspected.text
    assert inspected.json()["device_name"] == "ThinkPad T490"
    assert set(inspected.json()["requested_scopes"]) == {
        "chat:write",
        "conversations:read",
        "workspaces:read",
        "workspaces:write",
        "patches:propose",
        "patches:apply",
        "factory:instantiate",
    }

    pending = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert pending.status_code == 200
    assert pending.json() == {"status": "pending"}

    approved = web.post(
        "/api/desktop/pairings/approve",
        json={"approval_token": pairing["approval_token"]},
        headers=HEADERS,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["device_name"] == "ThinkPad T490"
    assert (
        web.post(
            "/api/desktop/pairings/inspect",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 404
    )

    consumed = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert consumed.status_code == 200, consumed.text
    credentials = consumed.json()
    assert credentials["status"] == "authorized"
    token = credentials["device_token"]
    assert token.startswith("nxr_d_")

    identity = electron.get("/api/desktop/me", headers={"Authorization": f"Bearer {token}"})
    assert identity.status_code == 200
    assert identity.json()["user"]["email"] == "desktop-owner@example.com"
    assert set(identity.json()["scopes"]) == set(inspected.json()["requested_scopes"])

    listed = web.get("/api/desktop/devices")
    assert listed.status_code == 200
    [device] = listed.json()["devices"]
    assert device["id"] == credentials["device_id"]
    assert device["name"] == "ThinkPad T490"
    assert "token_hash" not in str(listed.json())

    revoked = web.delete(f"/api/desktop/devices/{credentials['device_id']}", headers=HEADERS)
    assert revoked.status_code == 204
    assert (
        electron.get("/api/desktop/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )


def test_approval_token_is_hashed_and_inspection_requires_web_session(
    logged_in: Factory, app: object, database: object
) -> None:
    web = logged_in("desktop-token-hash@example.com")
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings",
        json={"device_name": "IDE"},
        headers=DESKTOP_HEADERS,
    )
    assert started.status_code == 201
    approval_token = started.json()["approval_token"]

    assert (
        electron.post(
            "/api/desktop/pairings/inspect",
            json={"approval_token": approval_token},
        ).status_code
        == 401
    )
    assert (
        web.post(
            "/api/desktop/pairings/inspect",
            json={"approval_token": "x" * 43},
            headers=HEADERS,
        ).status_code
        == 404
    )
    with database.connect() as db:
        row = db.execute(
            "SELECT approval_token_hash FROM desktop_pairings WHERE id = ?",
            (started.json()["pairing_id"],),
        ).fetchone()
    assert row is not None
    assert row["approval_token_hash"] != approval_token
    assert len(row["approval_token_hash"]) == 64


def test_pairing_approval_token_is_single_use_and_verifier_is_required(
    logged_in: Factory, app: object
) -> None:
    web = logged_in("desktop-once@example.com")
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings", json={"device_name": "IDE"}, headers=DESKTOP_HEADERS
    )
    pairing = started.json()

    wrong_verifier = "wrong-verifier-value-that-is-long-enough-12345"
    assert (
        electron.post(
            "/api/desktop/pairings/consume",
            json={"pairing_id": pairing["pairing_id"], "verifier": wrong_verifier},
            headers=DESKTOP_HEADERS,
        ).status_code
        == 401
    )

    assert (
        web.post(
            "/api/desktop/pairings/approve",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 200
    )
    issued = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    ).json()
    assert issued["status"] == "authorized"

    repeated = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert repeated.status_code == 200
    assert repeated.json()["status"] == "consumed"
    assert "device_token" not in repeated.json()


def test_pairing_mutations_require_allowed_origin(logged_in: Factory, app: object) -> None:
    web = logged_in("desktop-origin@example.com")
    electron = TestClient(app)

    assert electron.post("/api/desktop/pairings", json={"device_name": "IDE"}).status_code == 403
    assert (
        electron.post(
            "/api/desktop/pairings",
            json={"device_name": "IDE"},
            headers={"Origin": "https://evil.example", **DESKTOP_HEADERS},
        ).status_code
        == 403
    )
    assert (
        electron.post(
            "/api/desktop/pairings",
            json={"device_name": "IDE"},
            headers={**HEADERS, **DESKTOP_HEADERS},
        ).status_code
        == 403
    )
    assert (
        electron.post(
            "/api/desktop/pairings",
            json={"device_name": "IDE"},
            headers=DESKTOP_HEADERS,
        ).status_code
        == 201
    )
    assert (
        web.post(
            "/api/desktop/pairings/approve",
            json={"approval_token": "x" * 43},
        ).status_code
        == 403
    )


def test_expired_pairing_cannot_be_approved_or_consumed(
    logged_in: Factory, app: object, database: object
) -> None:
    web = logged_in("desktop-expired@example.com")
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings", json={"device_name": "IDE"}, headers=DESKTOP_HEADERS
    )
    pairing = started.json()
    with database.connect() as db:
        db.execute(
            "UPDATE desktop_pairings SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?",
            (pairing["pairing_id"],),
        )

    assert (
        web.post(
            "/api/desktop/pairings/inspect",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 404
    )
    assert (
        web.post(
            "/api/desktop/pairings/approve",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 404
    )
    expired = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert expired.status_code == 200
    assert expired.json() == {"status": "expired"}


def test_disabled_user_cannot_consume_approved_pairing(
    logged_in: Factory, app: object, database: object
) -> None:
    web = logged_in("desktop-disabled@example.com")
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings", json={"device_name": "IDE"}, headers=DESKTOP_HEADERS
    )
    pairing = started.json()
    assert (
        web.post(
            "/api/desktop/pairings/approve",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 200
    )
    with database.connect() as db:
        db.execute(
            "UPDATE users SET is_active = 0 WHERE email = ?",
            ("desktop-disabled@example.com",),
        )

    rejected = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    )
    assert rejected.status_code == 200
    assert rejected.json() == {"status": "rejected"}


def test_user_cannot_revoke_another_users_device(logged_in: Factory, app: object) -> None:
    owner = logged_in("desktop-device-owner@example.com")
    other = logged_in("desktop-device-other@example.com")
    electron = TestClient(app)
    started = electron.post(
        "/api/desktop/pairings", json={"device_name": "IDE"}, headers=DESKTOP_HEADERS
    )
    pairing = started.json()
    assert (
        owner.post(
            "/api/desktop/pairings/approve",
            json={"approval_token": pairing["approval_token"]},
            headers=HEADERS,
        ).status_code
        == 200
    )
    issued = electron.post(
        "/api/desktop/pairings/consume",
        json={"pairing_id": pairing["pairing_id"], "verifier": pairing["verifier"]},
        headers=DESKTOP_HEADERS,
    ).json()
    response = other.delete(f"/api/desktop/devices/{issued['device_id']}", headers=HEADERS)
    assert response.status_code == 404
    assert owner.get("/api/desktop/devices").json()["devices"][0]["status"] == "active"
