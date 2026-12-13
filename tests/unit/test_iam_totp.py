"""TOTP (RFC 6238) y cifrado del secreto (ADR-0056)."""

import base64
import os
import stat
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag

from nexaro_core.identity.totp import (
    SecretCipher,
    code_at,
    current_step,
    decode_key,
    generate_secret,
    load_or_create_key_file,
    match_step,
    provisioning_uri,
)

# Vectores del apéndice B de RFC 6238 (SHA-1). El secreto es "12345678901234567890" en ASCII.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("unix_time", "expected"),
    [
        (59, "287082"),
        (1111111109, "081804"),
        (1111111111, "050471"),
        (1234567890, "005924"),
        (2000000000, "279037"),
        (20000000000, "353130"),
    ],
)
def test_rfc6238_vectors(unix_time: int, expected: str) -> None:
    assert code_at(RFC_SECRET, current_step(unix_time)) == expected


def test_secret_is_160_bits_base32_without_padding() -> None:
    secret = generate_secret()
    assert "=" not in secret
    assert len(base64.b32decode(secret + "=" * (-len(secret) % 8))) == 20
    assert generate_secret() != secret


def test_window_allows_one_step_of_clock_drift_only() -> None:
    secret = generate_secret()
    now = 1_700_000_000
    step = current_step(now)
    for delta in (-1, 0, 1):
        assert match_step(secret, code_at(secret, step + delta), last_used_step=0, now=now)
    for delta in (-2, 2):
        assert match_step(secret, code_at(secret, step + delta), last_used_step=0, now=now) is None


def test_used_step_cannot_be_reused() -> None:
    secret = generate_secret()
    now = 1_700_000_000
    step = current_step(now)
    code = code_at(secret, step)
    assert match_step(secret, code, last_used_step=step - 1, now=now) == step
    assert match_step(secret, code, last_used_step=step, now=now) is None
    # Tampoco un código anterior al último usado (dentro de la ventana).
    assert match_step(secret, code_at(secret, step - 1), last_used_step=step, now=now) is None


@pytest.mark.parametrize("code", ["", "12345", "1234567", "abcdef", "12 34 5x"])
def test_malformed_codes_never_match(code: str) -> None:
    assert match_step(generate_secret(), code, last_used_step=0) is None


def test_codes_with_spaces_are_accepted() -> None:
    secret = generate_secret()
    now = 1_700_000_000
    code = code_at(secret, current_step(now))
    assert match_step(secret, f"{code[:3]} {code[3:]}", last_used_step=0, now=now)


def test_provisioning_uri_has_the_standard_shape() -> None:
    uri = provisioning_uri("JBSWY3DPEHPK3PXP", "a@example.com")
    assert uri.startswith("otpauth://totp/NEXARO:a@example.com?")
    for part in ("secret=JBSWY3DPEHPK3PXP", "issuer=NEXARO", "digits=6", "period=30"):
        assert part in uri


def test_cipher_round_trip_and_binding_to_user() -> None:
    cipher = SecretCipher(os.urandom(32))
    sealed = cipher.encrypt("user-a", "JBSWY3DPEHPK3PXP")
    assert "JBSWY3DPEHPK3PXP" not in sealed
    assert cipher.decrypt("user-a", sealed) == "JBSWY3DPEHPK3PXP"
    assert cipher.encrypt("user-a", "JBSWY3DPEHPK3PXP") != sealed  # nonce aleatorio
    with pytest.raises(InvalidTag):
        cipher.decrypt("user-b", sealed)  # copiado a otro usuario no descifra
    with pytest.raises(InvalidTag):
        SecretCipher(os.urandom(32)).decrypt("user-a", sealed)  # otra clave


def test_key_must_be_32_bytes_of_base64() -> None:
    assert len(decode_key(base64.b64encode(os.urandom(32)).decode())) == 32
    with pytest.raises(ValueError):
        decode_key(base64.b64encode(os.urandom(16)).decode())
    with pytest.raises(ValueError):
        decode_key("no es base64 ***")


def test_key_file_is_created_once_with_owner_only_permissions(tmp_path: Path) -> None:
    path = tmp_path / "datos" / "iam-totp.key"
    first = load_or_create_key_file(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_or_create_key_file(path) == first
