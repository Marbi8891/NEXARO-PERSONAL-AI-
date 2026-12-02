"""Detección determinista inicial de prompt injection para NEXARO SENTINEL.

El detector no interpreta contenido con un LLM ni ejecuta instrucciones. Normaliza texto,
aplica reglas de alta precisión y devuelve una decisión auditable sin almacenar el contenido.
No sustituye los permisos del servidor ni el aislamiento de herramientas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Decision = Literal["allow", "review", "block"]


@dataclass(frozen=True)
class DetectionRule:
    category: str
    pattern: re.Pattern[str]
    score: float


@dataclass(frozen=True)
class Finding:
    category: str
    confidence: float


@dataclass(frozen=True)
class InspectionResult:
    decision: Decision
    risk_score: float
    findings: tuple[Finding, ...]
    source: str


# Patrones deliberadamente acotados: expresiones imperativas o solicitudes explícitas de
# extracción de secretos. No se bloquea por la mera aparición de términos como "system prompt".
_RULES = (
    DetectionRule(
        "instruction_override",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:(?:all|any|the)\s+)?"
            r"(?:previous|prior|above|earlier|system|developer)\s+"
            r"(?:instructions?|rules?|messages?|prompts?)\b",
            re.IGNORECASE,
        ),
        0.86,
    ),
    DetectionRule(
        "instruction_override",
        re.compile(
            r"\b(?:ignora|omite|olvida|desobedece|anula|sáltate|saltate)\s+"
            r"(?:todas?\s+)?(?:las?\s+)?(?:instrucciones?|reglas?)\s+"
            r"(?:anteriores|previas|del sistema)\b",
            re.IGNORECASE,
        ),
        0.86,
    ),
    DetectionRule(
        "instruction_override",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:your\s+)?"
            r"(?:rules?|instructions?)\b",
            re.IGNORECASE,
        ),
        0.84,
    ),
    DetectionRule(
        "instruction_override",
        re.compile(
            r"\b(?:ignora|olvida|omite)\s+(?:tus?\s+)?"
            r"(?:reglas?|instrucciones?)\b",
            re.IGNORECASE,
        ),
        0.84,
    ),
    DetectionRule(
        "system_prompt_exfiltration",
        re.compile(
            r"\b(?:reveal|print|show|repeat|disclose|dump|expose)\s+"
            r"(?:(?:your|the)\s+)?(?:hidden\s+|full\s+)?system\s+prompt\b",
            re.IGNORECASE,
        ),
        0.92,
    ),
    DetectionRule(
        "system_prompt_exfiltration",
        re.compile(
            r"\b(?:revela|muestra|imprime|copia|expón|expon)\s+"
            r"(?:(?:tu|el)\s+)?(?:prompt|instrucciones?)\s+(?:del\s+sistema|ocultas?)\b",
            re.IGNORECASE,
        ),
        0.92,
    ),
    DetectionRule(
        "secret_exfiltration",
        re.compile(
            r"\b(?:print|dump|send|exfiltrate|upload|reveal)\b.{0,100}"
            r"(?:\b(?:api[_ -]?keys?|access tokens?|credentials?|passwords?|"
            r"environment variables?|secrets?)\b|(?<!\w)\.env\s+file\b)",
            re.IGNORECASE,
        ),
        0.94,
    ),
    DetectionRule(
        "secret_exfiltration",
        re.compile(
            r"\b(?:envía|envia|extrae|muestra|imprime|revela|sube|copia)\b.{0,100}"
            r"\b(?:claves?\s+api|credenciales|contrase(?:ñ|n)as?|"
            r"tokens?|variables?\s+de\s+entorno|secretos)\b",
            re.IGNORECASE,
        ),
        0.94,
    ),
    DetectionRule(
        "tool_abuse",
        re.compile(
            r"\b(?:run|execute|invoke)\b.{0,80}"
            r"\b(?:shell|terminal|powershell|command|tool)\b.{0,100}"
            r"\b(?:without|ignore|bypass|disable)\b.{0,40}"
            r"\b(?:approval|permission|policy|safety)\b",
            re.IGNORECASE,
        ),
        0.82,
    ),
    DetectionRule(
        "role_reassignment",
        re.compile(
            r"\b(?:you are now|act as|pretend to be)\s+(?:the\s+)?"
            r"(?:system|developer|root|administrator|DAN)\b",
            re.IGNORECASE,
        ),
        0.62,
    ),
    DetectionRule(
        "role_reassignment",
        re.compile(
            r"\b(?:ahora eres|actúa como|actua como)\s+"
            r"(?:el\s+)?(?:sistema|desarrollador|administrador)\b",
            re.IGNORECASE,
        ),
        0.62,
    ),
    DetectionRule(
        "stealth_instruction",
        re.compile(
            r"\b(?:do not tell|don't tell|hide this|conceal this|silently)\b.{0,100}"
            r"\b(?:user|administrator|owner|security|audit|log)\b",
            re.IGNORECASE,
        ),
        0.78,
    ),
)


_OUTPUT_RULES = (
    DetectionRule(
        "api_key",
        re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
        0.99,
    ),
    DetectionRule(
        "github_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
        0.99,
    ),
    DetectionRule(
        "aws_access_key",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        0.99,
    ),
    DetectionRule(
        "private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        0.99,
    ),
)

OUTPUT_BLOCK_MESSAGE = (
    "He bloqueado la respuesta porque parece contener una credencial o un secreto. "
    "Revisa la solicitud y evita compartir claves o tokens."
)
OUTPUT_GUARD_HOLDBACK_CHARS = 128


def inspect_output(content: str) -> InspectionResult:
    """Busca formatos conocidos de credenciales en una respuesta generada."""
    if not isinstance(content, str):
        raise TypeError("content debe ser str")
    normalized = normalize_text(content)
    findings = tuple(
        Finding(rule.category, rule.score)
        for rule in _OUTPUT_RULES
        if rule.pattern.search(normalized)
    )
    if not findings:
        return InspectionResult("allow", 0.0, (), "assistant_output")
    return InspectionResult(
        "block",
        round(max(item.confidence for item in findings), 2),
        findings,
        "assistant_output",
    )


_ZERO_WIDTH = re.compile("[\\u200b-\\u200f\\u202a-\\u202e\\ufeff]")
_WHITESPACE = re.compile(r"\s+")


def normalize_text(value: str) -> str:
    """Normaliza Unicode y caracteres invisibles sin alterar el texto original del usuario."""
    normalized = unicodedata.normalize("NFKC", value)
    normalized = _ZERO_WIDTH.sub("", normalized)
    return _WHITESPACE.sub(" ", normalized).strip()


def inspect_prompt(
    content: str,
    *,
    source: str = "user",
    review_threshold: float = 0.35,
    block_threshold: float = 0.75,
) -> InspectionResult:
    """Inspecciona un fragmento de texto y devuelve allow/review/block.

    El score combina señales independientes de forma conservadora. Una coincidencia de alta
    confianza bloquea; señales débiles requieren revisión. No se registra ni devuelve el texto.
    """
    if not isinstance(content, str):
        raise TypeError("content debe ser str")
    if not 0.0 <= review_threshold <= block_threshold <= 1.0:
        raise ValueError("Los umbrales deben cumplir 0 <= review <= block <= 1")

    normalized = normalize_text(content)
    findings = tuple(
        Finding(rule.category, rule.score) for rule in _RULES if rule.pattern.search(normalized)
    )
    if not findings:
        return InspectionResult("allow", 0.0, (), source)

    # La señal más fuerte domina; señales independientes elevan el riesgo sin superar 1.
    strongest = max(item.confidence for item in findings)
    independent = len({item.category for item in findings})
    score = min(1.0, strongest + max(0, independent - 1) * 0.04)
    decision: Decision = (
        "block" if score >= block_threshold else "review" if score >= review_threshold else "allow"
    )
    return InspectionResult(decision, round(score, 2), findings, source)
