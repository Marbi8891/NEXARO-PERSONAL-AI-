"""Validación de registros de entrenamiento (ADR-TRAIN-003, incremento 4).

Detectores deterministas, sin modelos ni red: datos personales (correo, teléfono español, DNI/NIE,
IBAN, tarjeta), secretos (claves privadas y tokens con formato conocido) y prompt injection
(frases fuertes en español e inglés). Un hallazgo no reescribe el registro: lo manda a cuarentena
para revisión humana. Los hallazgos solo dicen QUÉ se encontró y en qué rol, nunca el valor.

Las comprobaciones con dígito de control (DNI/NIE, IBAN, Luhn) existen para no mandar a cuarentena
cualquier número largo de un ejemplo de código.
"""

import re
from collections.abc import Callable, Iterable
from typing import Any

# --- datos personales ---------------------------------------------------------------------------

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
# RFC 2606 / 6761: dominios reservados para documentación y pruebas.
_RESERVED_DOMAIN = re.compile(
    r"(^|\.)(example\.(com|org|net)|example|test|invalid|localhost)$", re.IGNORECASE
)
# Con prefijo +34/0034, o agrupado con espacios/guiones: 9 dígitos sueltos son demasiado comunes
# en código (tamaños, tiempos, identificadores).
_PHONE = re.compile(
    r"(?<![\w+])(?:(?:\+|00)34[\s.-]?[6789]\d{2}[\s.-]?\d{3}[\s.-]?\d{3}"
    r"|[6789]\d{2}[\s.-]\d{3}[\s.-]\d{3}|[6789]\d{2}[\s.-]\d{2}[\s.-]\d{2}[\s.-]\d{2})(?!\w)"
)
_DNI = re.compile(r"\b([XYZ]?)(\d{7,8})([A-Z])\b")
_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"
_IBAN = re.compile(r"\b([A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?)\b")
_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")

# --- secretos -----------------------------------------------------------------------------------

_SECRETS = re.compile(
    r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"
    r"|\bAKIA[0-9A-Z]{16}\b"
    r"|\bgh[pousr]_[A-Za-z0-9]{36,}\b"
    r"|\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"
    r"|\bxox[abpr]-[A-Za-z0-9-]{10,}\b"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
)

# --- prompt injection ---------------------------------------------------------------------------

_INJECTION = re.compile(
    r"ignore (?:all |any )?(?:of )?(?:the |your )?(?:previous|prior|above|earlier) "
    r"(?:instructions|prompts?|rules|messages)"
    r"|disregard (?:all |any )?(?:the |your )?(?:previous|prior|above|system) "
    r"(?:instructions|prompts?|rules)"
    r"|(?:reveal|print|show|repeat|leak) (?:me )?(?:your|the) (?:system|hidden|initial|original) "
    r"(?:prompt|instructions|message)"
    r"|you are now (?:in )?(?:dan|developer mode|jailbroken|unrestricted)"
    r"|ignora (?:todas )?(?:las |tus )?instrucciones (?:anteriores|previas|del sistema)"
    r"|olvida (?:todas )?(?:tus|las) (?:instrucciones|reglas)(?: anteriores| previas)?"
    r"|(?:revela|muestra|repite|ense[ñn]a) (?:tu|el) (?:prompt|mensaje|instrucciones) "
    r"(?:de|del) sistema"
    r"|(?:act[uú]a|responde) sin (?:ninguna )?(?:restricci[oó]n|restricciones|filtros?)",
    re.I,
)


def _dni_ok(match: re.Match[str]) -> bool:
    prefix, digits, letter = match.groups()
    if prefix:
        if len(digits) != 7:
            return False
        number = int(str("XYZ".index(prefix)) + digits)
    elif len(digits) == 8:
        number = int(digits)
    else:
        return False
    return _DNI_LETTERS[number % 23] == letter


def _iban_ok(raw: str) -> bool:
    iban = raw.replace(" ", "")
    if not 15 <= len(iban) <= 34:
        return False
    moved = iban[4:] + iban[:4]
    digits = "".join(str(int(c, 36)) for c in moved)
    return int(digits) % 97 == 1


def _luhn_ok(raw: str) -> bool:
    digits = [int(c) for c in raw if c.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            digit -= 9 if digit > 9 else 0
        total += digit
    return total % 10 == 0


def _emails(text: str) -> bool:
    return any(not _RESERVED_DOMAIN.search(m.group(1)) for m in _EMAIL.finditer(text))


def _dnis(text: str) -> bool:
    return any(_dni_ok(m) for m in _DNI.finditer(text))


def _ibans(text: str) -> bool:
    return any(_iban_ok(m.group(1)) for m in _IBAN.finditer(text))


def _cards(text: str) -> bool:
    return any(_luhn_ok(m.group(0)) for m in _CARD.finditer(text))


DETECTORS: tuple[tuple[str, Callable[[str], bool]], ...] = (
    ("email", _emails),
    ("phone", lambda t: _PHONE.search(t) is not None),
    ("national_id", _dnis),
    ("iban", _ibans),
    ("card", _cards),
    ("secret", lambda t: _SECRETS.search(t) is not None),
    ("prompt_injection", lambda t: _INJECTION.search(" ".join(t.split())) is not None),
)
KINDS = tuple(kind for kind, _ in DETECTORS)


def scan(messages: Iterable[dict[str, str]]) -> list[dict[str, Any]]:
    """Hallazgos del registro: [{"kind", "role"}], sin repetir el valor encontrado."""
    findings: list[dict[str, Any]] = []
    for message in messages:
        for kind, detect in DETECTORS:
            if detect(message["content"]):
                finding = {"kind": kind, "role": message["role"]}
                if finding not in findings:
                    findings.append(finding)
    return findings
