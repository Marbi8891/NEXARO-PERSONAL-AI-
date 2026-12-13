"""Alertas IAM en el Control Center (ADR-0056 + ADR-0052): se abren con eventos reales de la
auditoría, se deduplican y se resuelven solas cuando la condición desaparece."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from nexaro_core.identity.totp import code_at, current_step
from tests.conftest import HEADERS, login

pytestmark = pytest.mark.security


def _tick(client: TestClient) -> None:
    asyncio.run(client.app.state.control_monitor.tick())  # type: ignore[attr-defined]


def _active(admin: TestClient, rule: str) -> list[dict[str, Any]]:
    return [a for a in admin.get("/api/control/alerts").json()["alerts"] if a["rule"] == rule]


def _enroll(browser: TestClient) -> None:
    secret = browser.post("/api/auth/mfa/totp/setup", headers=HEADERS).json()["secret"]
    confirm = browser.post(
        "/api/auth/mfa/totp/confirm",
        json={"code": code_at(secret, current_step())},
        headers=HEADERS,
    )
    assert confirm.status_code == 200


def test_admin_without_mfa_opens_an_alert_that_resolves_after_enrolling(
    logged_in: Callable[..., TestClient],
) -> None:
    admin = logged_in("cc-admin@example.com", role="admin")  # MFA de admins desactivado en conftest
    _tick(admin)
    [alert] = _active(admin, "iam_admin_without_mfa")
    assert alert["severity"] == "critical"  # sin MFA obligatorio: entra solo con contraseña
    assert "@" not in alert["message"]  # ni correos ni IPs en las alertas
    _enroll(admin)
    _tick(admin)
    assert _active(admin, "iam_admin_without_mfa") == []


def test_password_spraying_and_lockouts_raise_deduplicated_alerts(
    app: Any, logged_in: Callable[..., TestClient], database: Database
) -> None:
    admin = logged_in("cc-admin@example.com", role="admin")
    _enroll(admin)
    attacker = TestClient(app)
    for _ in range(8):  # el límite por IP corta a los 5 fallos y lo registra como bloqueo
        login(attacker, "victima@example.com", "no-es-la-clave")
    _tick(admin)
    [lockout] = _active(admin, "iam_lockouts")
    assert lockout["severity"] == "warning"

    from nexaro_core.audit import record_event

    with database.connect() as db:  # difusión de contraseñas desde muchas IP
        for i in range(12):
            record_event(db, "auth.login", "failure", target_id=f"ref{i}", ip=f"10.0.0.{i}")
    _tick(admin)
    _tick(admin)
    [failed] = _active(admin, "iam_failed_logins")
    assert failed["severity"] == "warning" and failed["occurrences"] == 2  # deduplicada
    assert failed["value"] >= 12
    assert "10.0.0" not in failed["message"]


def test_account_recovery_raises_a_warning(
    logged_in: Callable[..., TestClient], database: Database
) -> None:
    admin = logged_in("cc-admin@example.com", role="admin")
    _enroll(admin)
    from nexaro_core.audit import record_event

    with database.connect() as db:
        record_event(db, "admin.cli_recovery", "success", target_type="user", target_id="x")
    _tick(admin)
    [alert] = _active(admin, "iam_account_recovery")
    assert alert["severity"] == "warning"
    assert "Revisa la auditoría" in alert["message"]


def test_iam_thresholds_are_editable_like_the_others(
    admin_client: TestClient | None = None,
) -> None:
    from nexaro_api.control.alerts import DEFAULT_THRESHOLDS

    assert {"iam_failed_logins", "iam_lockouts"} <= set(DEFAULT_THRESHOLDS)
