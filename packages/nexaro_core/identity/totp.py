"""TOTP (RFC 6238) con la biblioteca estándar y cifrado del secreto en reposo (ADR-0056).

Parámetros compatibles con Google Authenticator, Microsoft Authenticator, Authy y cualquier
aplicación RFC 6238: HMAC-SHA1, 6 dígitos, pasos de 30 s. Se acepta un paso de margen a cada lado
(reloj del móvil desajustado) y nunca un paso igual o anterior al último usado (antirreplay).
"""

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from pathlib import Path
from urllib.parse import quote, urlencode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DIGITS = 6
PERIOD = 30
WINDOW = 1
SECRET_BYTES = 20  # 160 bits, lo que recomienda RFC 4226
_CIPHER_VERSION = "v1"


def generate_secret() -> str:
    """Secreto nuevo en base32 sin relleno (lo que esperan las apps autenticadoras)."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")


def _secret_bytes(secret_b32: str) -> bytes:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    return base64.b32decode(padded)


def code_at(secret_b32: str, step: int) -> str:
    digest = hmac.new(_secret_bytes(secret_b32), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**DIGITS).zfill(DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // PERIOD)


def normalize_code(code: str) -> str:
    return "".join(ch for ch in code if not ch.isspace())


def match_step(
    secret_b32: str, code: str, *, last_used_step: int, now: float | None = None
) -> int | None:
    """Paso que coincide con el código, o None. Nunca devuelve un paso <= last_used_step."""
    code = normalize_code(code)
    if len(code) != DIGITS or not code.isdigit():
        return None
    step = current_step(now)
    matched = None
    for candidate in range(step - WINDOW, step + WINDOW + 1):
        # Se comparan todos los candidatos (tiempo constante respecto a cuál coincide).
        if hmac.compare_digest(code_at(secret_b32, candidate), code) and candidate > last_used_step:
            matched = candidate
    return matched


def provisioning_uri(secret_b32: str, account: str, issuer: str = "NEXARO") -> str:
    label = quote(f"{issuer}:{account}", safe=":@")
    query = urlencode(
        {
            "secret": secret_b32,
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": DIGITS,
            "period": PERIOD,
        }
    )
    return f"otpauth://totp/{label}?{query}"


class TotpKeyError(Exception):
    """El secreto guardado no se descifra con la clave actual del servidor: clave perdida o
    cambiada (p. ej. al restaurar una copia sin ella)."""


class SecretCipher:
    """AES-256-GCM con el `user_id` como dato asociado: copiado a otra fila, no descifra."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("La clave TOTP debe tener 32 bytes")
        self._aead = AESGCM(key)

    def encrypt(self, user_id: str, plaintext: str) -> str:
        nonce = os.urandom(12)
        sealed = self._aead.encrypt(nonce, plaintext.encode("utf-8"), user_id.encode("utf-8"))
        return f"{_CIPHER_VERSION}:{base64.b64encode(nonce + sealed).decode('ascii')}"

    def decrypt(self, user_id: str, token: str) -> str:
        version, _, payload = token.partition(":")
        if version != _CIPHER_VERSION:
            raise ValueError("Formato de secreto cifrado desconocido")
        raw = base64.b64decode(payload)
        try:
            plain = self._aead.decrypt(raw[:12], raw[12:], user_id.encode("utf-8"))
        except InvalidTag:
            raise TotpKeyError("El secreto TOTP no se descifra con la clave actual") from None
        return plain.decode("utf-8")


def decode_key(value: str) -> bytes:
    try:
        key = base64.b64decode(value.strip(), validate=True)
    except ValueError as exc:
        raise ValueError("IAM_TOTP_ENCRYPTION_KEY no es base64 válido") from exc
    if len(key) != 32:
        raise ValueError("IAM_TOTP_ENCRYPTION_KEY debe ser de 32 bytes (44 caracteres en base64)")
    return key


def load_or_create_key_file(path: Path) -> bytes:
    """Clave en archivo (solo fuera de producción). Se crea de forma exclusiva con permisos 0600."""
    try:
        return decode_key(path.read_text(encoding="ascii"))
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    value = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # otro proceso la creó a la vez: se usa la suya
        return decode_key(path.read_text(encoding="ascii"))
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(value)
    return decode_key(value)
