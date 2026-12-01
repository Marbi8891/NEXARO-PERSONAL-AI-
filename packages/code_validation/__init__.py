"""Code Validation Engine (ADR-0041): comprueba el código que genera la IA antes de darlo por
bueno. Paquete puro: sin FastAPI ni productos, sin ejecutar código en el proceso."""

from code_validation.engine import validate
from code_validation.report import render, to_dict
from code_validation.schemas import (
    ExecutionResult,
    Issue,
    Requirement,
    RequirementStatus,
    SourceFile,
    ValidationReport,
    ValidationStatus,
)

__all__ = [
    "ExecutionResult",
    "Issue",
    "Requirement",
    "RequirementStatus",
    "SourceFile",
    "ValidationReport",
    "ValidationStatus",
    "render",
    "to_dict",
    "validate",
]
