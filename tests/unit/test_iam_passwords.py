"""Hash Argon2id, compatibilidad con scrypt heredado y política de contraseñas (ADR-0056)."""

import pytest

from nexaro_core.security import (
    check_password,
    hash_password,
    needs_rehash,
    password_problems,
    verify_password,
)
from nexaro_core.security.passwords import legacy_scrypt_hash

GOOD = "una frase larga de verdad"


def test_new_hashes_are_argon2id_with_owasp_parameters() -> None:
    encoded = hash_password(GOOD)
    assert encoded.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert verify_password(GOOD, encoded)
    assert not verify_password(GOOD + "x", encoded)
    assert not needs_rehash(encoded)
    assert hash_password(GOOD) != encoded  # sal aleatoria


def test_legacy_scrypt_hashes_still_verify_and_need_rehash() -> None:
    legacy = legacy_scrypt_hash(GOOD)
    assert verify_password(GOOD, legacy)
    assert not verify_password("otra cosa distinta", legacy)
    assert needs_rehash(legacy)


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "texto-plano",
        "$argon2i$v=19$m=19456,t=2,p=1$c2FsdHNhbHQ$aGFzaA",
        "$argon2id$roto",
        "bcrypt$algo",
    ],
)
def test_unknown_or_broken_hashes_never_verify(encoded: str) -> None:
    assert not verify_password(GOOD, encoded)
    assert needs_rehash(encoded)


def test_weaker_argon2_parameters_need_rehash() -> None:
    from argon2 import PasswordHasher

    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(GOOD)
    assert verify_password(GOOD, weak)
    assert needs_rehash(weak)


@pytest.mark.parametrize(
    "password",
    [
        "corta",
        "aaaaaaaaaaaa",
        "abababababab",
        "password1234",
        "Password1234",
        "123456789012",
        "qwertyuiopas",
        "contraseña123",
        "lkjhgfdsapoi",  # trozo de la fila del teclado al revés
        "a\x00bcdefghijklm",
    ],
)
def test_weak_passwords_are_rejected(password: str) -> None:
    assert password_problems(password)
    with pytest.raises(ValueError):
        check_password(password)


@pytest.mark.parametrize(
    "password",
    [
        GOOD,
        "correct-horse-battery",
        "Mañana desayuno churros",  # Unicode y espacios: frases de paso
        "x" * 3 + "Zq9!" + "frase con espacios",
        "€" * 4 + "contraseña de gestor 8f2b",
    ],
)
def test_passphrases_and_manager_passwords_are_accepted(password: str) -> None:
    assert password_problems(password) == []


def test_length_limits() -> None:
    assert password_problems("a1b2c3d4e5f6" * 86)  # > 1024
    assert password_problems("k" * 11)


def test_password_cannot_contain_the_email_local_part() -> None:
    assert password_problems("mrabeh-segura-2026", "mrabeh@example.com")
    assert password_problems("mrabeh-segura-2026", "otro@example.com") == []
