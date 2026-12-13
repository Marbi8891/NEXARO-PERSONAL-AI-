"""Recuperación de último recurso desde la consola (ADR-0056)."""

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from nexaro_api import iam_recovery
from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from nexaro_core.identity import create_iam_session, create_user, verify_user_password
from nexaro_core.identity.mfa import generate_recovery_codes, mfa_status
from tests.conftest import PASSWORD


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    path = tmp_path / "nexaro.db"
    monkeypatch.setenv("DATABASE_PATH", str(path))
    from nexaro_core.config import get_settings

    get_settings.cache_clear()
    database = Database(path)
    database.ensure_parent()
    migrate(database)
    with database.connect() as db:
        user_id = create_user(db, "admin@example.com", PASSWORD, approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        db.execute(
            "INSERT INTO user_totp (user_id, secret_enc, confirmed_at, created_at)"
            " VALUES (?, 'v1:xxxxxxxxxxxxxxxxxxxxxxxx', 1, 1)",
            (user_id,),
        )
        generate_recovery_codes(db, user_id)
        create_iam_session(db, user_id, lifetime=timedelta(days=1))
    yield path
    get_settings.cache_clear()


def answers(
    monkeypatch: pytest.MonkeyPatch, reason: str, passwords: list[str] | None = None
) -> None:
    monkeypatch.setattr("builtins.input", lambda _: reason)
    queue = list(passwords or [])
    monkeypatch.setattr(iam_recovery.getpass, "getpass", lambda _: queue.pop(0))


def test_resets_mfa_and_password_with_backup_and_audit(
    db_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers(monkeypatch, "Perdí el móvil y los códigos", ["una frase nueva y segura"] * 2)
    iam_recovery.main(
        [
            "--confirm-database",
            str(db_path),
            "--email",
            "ADMIN@example.com",
            "--reset-mfa",
            "--reset-password",
        ]
    )
    with Database(db_path).connect() as db:
        user_id = db.execute("SELECT id FROM users").fetchone()["id"]
        status = mfa_status(db, user_id)
        assert (status.totp, status.recovery_codes) == (False, 0)
        assert verify_user_password(db, user_id, "una frase nueva y segura")
        assert (
            db.execute("SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL").fetchone()[0] == 0
        )
        event: Any = db.execute(
            "SELECT details FROM audit_events WHERE action = 'admin.cli_recovery'"
        ).fetchone()
        assert "Perdí el móvil" in event["details"]
    assert list(db_path.parent.glob("nexaro.pre-admin-*.db"))


@pytest.mark.parametrize(
    ("argv_extra", "reason", "message"),
    [
        ([], "motivo suficiente", "Indica --reset-mfa"),
        (["--reset-mfa"], "corto", "motivo"),
    ],
)
def test_refuses_without_action_or_reason(
    db_path: Path, monkeypatch: pytest.MonkeyPatch, argv_extra: list[str], reason: str, message: str
) -> None:
    answers(monkeypatch, reason)
    with pytest.raises(SystemExit, match=message):
        iam_recovery.main(
            ["--confirm-database", str(db_path), "--email", "admin@example.com", *argv_extra]
        )
    with Database(db_path).connect() as db:
        assert db.execute("SELECT COUNT(*) FROM user_totp").fetchone()[0] == 1


def test_refuses_a_different_database_path(db_path: Path, tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="no coincide"):
        iam_recovery.main(
            [
                "--confirm-database",
                str(tmp_path / "otra.db"),
                "--email",
                "admin@example.com",
                "--reset-mfa",
            ]
        )


def test_weak_password_changes_nothing(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    answers(monkeypatch, "Olvidé la contraseña del todo", ["password1234"] * 2)
    with pytest.raises(SystemExit, match="No se ha modificado nada"):
        iam_recovery.main(
            [
                "--confirm-database",
                str(db_path),
                "--email",
                "admin@example.com",
                "--reset-mfa",
                "--reset-password",
            ]
        )
    with Database(db_path).connect() as db:
        assert db.execute("SELECT COUNT(*) FROM user_totp").fetchone()[0] == 1
        user_id = db.execute("SELECT id FROM users").fetchone()["id"]
        assert verify_user_password(db, user_id, PASSWORD)
