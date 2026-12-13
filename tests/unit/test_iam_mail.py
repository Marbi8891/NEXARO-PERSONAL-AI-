"""Envío de correo y comprobación de filtraciones (ADR-0056), sin red."""

import hashlib
import stat
from email import message_from_bytes, policy
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import HTTPException

from nexaro_api.iam import ensure_not_breached
from nexaro_core.config import Settings
from nexaro_core.mail import FileMailSender, SmtpMailSender, send_quietly


def test_file_sender_writes_private_eml_files(tmp_path: Path) -> None:
    sender = FileMailSender(tmp_path / "outbox")
    sender.send("a@example.com", "Asunto", "Cuerpo con ñ")
    (path,) = (tmp_path / "outbox").glob("*.eml")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    message = message_from_bytes(path.read_bytes(), policy=policy.default)
    assert (message["To"], message["Subject"]) == ("a@example.com", "Asunto")
    assert "Cuerpo con ñ" in message.get_content()


def test_smtp_sender_uses_starttls_and_login(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            calls.append(("connect", host, port))

        def __enter__(self) -> "FakeSMTP":
            return self

        def __exit__(self, *_: object) -> None:
            calls.append(("quit",))

        def starttls(self, context: Any) -> None:
            calls.append(("starttls",))

        def login(self, user: str, password: str) -> None:
            calls.append(("login", user))

        def send_message(self, message: Any) -> None:
            calls.append(("send", message["To"]))

    monkeypatch.setattr("nexaro_core.mail.smtplib.SMTP", FakeSMTP)
    SmtpMailSender("smtp.example.com", 587, "NEXARO <n@example.com>", "user", "pw").send(
        "a@example.com", "Hola", "texto"
    )
    assert [c[0] for c in calls] == ["connect", "starttls", "login", "send", "quit"]


def test_send_quietly_never_raises() -> None:
    class Broken:
        enabled = True

        def send(self, to: str, subject: str, body: str) -> None:
            raise OSError("sin red")

    send_quietly(Broken(), "a@example.com", "x", "y")


def _hibp(monkeypatch: pytest.MonkeyPatch, body: str | Exception) -> list[str]:
    asked: list[str] = []

    def fake_get(url: str, **_: Any) -> httpx.Response:
        asked.append(url)
        if isinstance(body, Exception):
            raise body
        return httpx.Response(200, text=body, request=httpx.Request("GET", url))

    monkeypatch.setattr("nexaro_api.iam.httpx.get", fake_get)
    return asked


def test_breached_password_is_rejected_using_only_the_hash_prefix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    password = "una frase filtrada cualquiera"
    digest = hashlib.sha1(password.encode()).hexdigest().upper()  # noqa: S324 (protocolo HIBP)
    asked = _hibp(monkeypatch, f"0000000000000000000000000000000000A:0\n{digest[5:]}:42\n")
    with pytest.raises(HTTPException) as info:
        ensure_not_breached(Settings(iam_password_breach_check=True), password)
    assert info.value.status_code == 400
    assert asked == [f"https://api.pwnedpasswords.com/range/{digest[:5]}"]
    assert password not in asked[0] and digest[5:] not in asked[0]


def test_padding_entries_with_zero_count_do_not_match(monkeypatch: pytest.MonkeyPatch) -> None:
    password = "otra frase cualquiera segura"
    digest = hashlib.sha1(password.encode()).hexdigest().upper()  # noqa: S324
    _hibp(monkeypatch, f"{digest[5:]}:0\n")
    ensure_not_breached(Settings(iam_password_breach_check=True), password)


def test_breach_check_is_off_by_default_and_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _hibp(monkeypatch, httpx.ConnectError("sin Internet"))
    ensure_not_breached(Settings(), "cualquier frase larga")
    assert asked == []
    ensure_not_breached(Settings(iam_password_breach_check=True), "cualquier frase larga")
    assert len(asked) == 1
