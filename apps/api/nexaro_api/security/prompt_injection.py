"""Compatibilidad: el motor SENTINEL vive en nexaro_core.security."""

from nexaro_core.security.prompt_injection import (
    DetectionRule,
    Finding,
    InspectionResult,
    inspect_prompt,
    normalize_text,
)

__all__ = [
    "DetectionRule",
    "Finding",
    "InspectionResult",
    "inspect_prompt",
    "normalize_text",
]
