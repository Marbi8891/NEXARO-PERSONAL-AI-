"""Política de contraseñas (ADR-0056, OWASP ASVS V2.1 / NIST SP 800-63B).

- Mínimo 12 caracteres y máximo 1024 (frases largas y gestores de contraseñas).
- Cualquier carácter imprimible, incluidos espacios y Unicode; sin reglas de composición.
- Sin caducidad periódica.
- Se rechazan contraseñas triviales: un solo carácter repetido, secuencias, el propio correo y
  una lista corta de contraseñas comunes de 12 o más caracteres.

La lista local es deliberadamente pequeña: no sustituye a una comprobación contra filtraciones
reales. Esa comprobación (Have I Been Pwned por k-anonimato) es opcional y vive en la API, porque
necesita red y NEXARO funciona sin conexión por defecto.
"""

import unicodedata

from nexaro_core.security.passwords import MIN_PASSWORD_LENGTH

MAX_PASSWORD_LENGTH = 1024

# Contraseñas de 12+ caracteres que aparecen en las listas públicas de las más usadas.
COMMON_PASSWORDS = frozenset(
    {
        "123456789012",
        "1234567890123",
        "12345678901234",
        "123456123456",
        "111111111111",
        "000000000000",
        "qwertyuiopas",
        "qwertyuiop123",
        "qwerty123456",
        "qwertyqwerty",
        "1q2w3e4r5t6y",
        "1qaz2wsx3edc",
        "password1234",
        "password12345",
        "password123456",
        "passwordpassword",
        "iloveyou1234",
        "abcdefghijkl",
        "abc123abc123",
        "contraseña123",
        "contrasena123",
        "contraseña1234",
        "contrasena1234",
        "administrator",
        "administrador",
        "letmeinletmein",
        "welcome12345",
        "bienvenido123",
        "changeme1234",
        "nexaro123456",
        "nexaronexaro",
    }
)

_SEQUENCES = (
    "0123456789012345678901234567890",
    "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqrstuvwxyz",
    "qwertyuiopasdfghjklzxcvbnmqwertyuiopasdfghjklzxcvbnm",
)


def _normalize(password: str) -> str:
    return unicodedata.normalize("NFKC", password).casefold()


def password_problems(password: str, email: str | None = None) -> list[str]:
    """Lista de motivos por los que la contraseña no es aceptable (vacía = aceptable)."""
    if not isinstance(password, str):
        return ["La contraseña no es válida"]
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"Debe tener al menos {MIN_PASSWORD_LENGTH} caracteres")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"No puede superar {MAX_PASSWORD_LENGTH} caracteres")
    if any(unicodedata.category(ch) == "Cc" for ch in password):
        problems.append("No puede contener caracteres de control")
    if problems:
        return problems

    normalized = _normalize(password)
    compact = normalized.replace(" ", "")
    if len(set(compact)) <= 2:
        problems.append("Es demasiado repetitiva")
    elif normalized in COMMON_PASSWORDS or compact in COMMON_PASSWORDS:
        problems.append("Es una contraseña muy común")
    elif any(compact in seq or compact in seq[::-1] for seq in _SEQUENCES):
        problems.append("Es una secuencia de teclado o numérica")
    if email:
        local = _normalize(email.split("@", 1)[0])
        if len(local) >= 4 and local in compact:
            problems.append("No puede contener tu correo")
    return problems


def check_password(password: str, email: str | None = None) -> None:
    """Lanza ValueError con el primer motivo si la contraseña no cumple la política."""
    problems = password_problems(password, email)
    if problems:
        raise ValueError(problems[0])
