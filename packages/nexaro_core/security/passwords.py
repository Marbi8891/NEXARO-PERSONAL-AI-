"""Hash de contraseñas (ADR-0056).

- Hashes nuevos: Argon2id con los parámetros mínimos de OWASP (m=19 MiB, t=2, p=1).
- Hashes heredados: scrypt con los parámetros fijos anteriores. Se siguen verificando y se
  reescriben como Argon2id en el siguiente inicio de sesión correcto (`needs_rehash`).

Un hash con un formato o unos parámetros desconocidos se rechaza: nunca se acepta un hash que no
podamos verificar con los parámetros esperados.
"""

import hashlib
import hmac
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12

# OWASP Password Storage Cheat Sheet: Argon2id con m=19 MiB, t=2, p=1 como configuración mínima.
ARGON2_TIME_COST = 2
ARGON2_MEMORY_COST_KIB = 19 * 1024
ARGON2_PARALLELISM = 1

_HASHER = PasswordHasher(
    time_cost=ARGON2_TIME_COST,
    memory_cost=ARGON2_MEMORY_COST_KIB,
    parallelism=ARGON2_PARALLELISM,
    hash_len=32,
    salt_len=16,
)

# Formato heredado (anterior a ADR-0056). Solo se verifica; nunca se genera en producción.
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=64,
        maxmem=SCRYPT_MAXMEM,
    )


def legacy_scrypt_hash(password: str) -> str:
    """Genera un hash en el formato heredado. Solo para pruebas de compatibilidad."""
    salt = secrets.token_bytes(16)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${_scrypt(password, salt).hex()}"


def hash_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"La contraseña debe tener al menos {MIN_PASSWORD_LENGTH} caracteres")
    return _HASHER.hash(password)


def _verify_scrypt(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt_hex, expected_hex = encoded.split("$")
        if algorithm != "scrypt" or (int(n), int(r), int(p)) != (SCRYPT_N, SCRYPT_R, SCRYPT_P):
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
        if len(salt) != 16 or len(expected) != 64:
            return False
        return hmac.compare_digest(_scrypt(password, salt), expected)
    except (ValueError, TypeError, MemoryError, OverflowError):
        return False


def verify_password(password: str, encoded: str) -> bool:
    if not isinstance(password, str) or not isinstance(encoded, str):
        return False
    if encoded.startswith("$argon2id$"):
        try:
            return _HASHER.verify(encoded, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError, ValueError):
            return False
    if encoded.startswith("scrypt$"):
        return _verify_scrypt(password, encoded)
    return False


def needs_rehash(encoded: str) -> bool:
    """True si el hash es heredado o usa parámetros Argon2id distintos de los actuales."""
    if not encoded.startswith("$argon2id$"):
        return True
    try:
        return _HASHER.check_needs_rehash(encoded)
    except (InvalidHashError, ValueError):
        return True
