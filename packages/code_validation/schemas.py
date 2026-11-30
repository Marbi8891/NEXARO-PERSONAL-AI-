"""Contratos del Code Validation Engine. Sin FastAPI ni productos (ADR-0001): lo usan el chat,
la API y, más adelante, la Fábrica."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

Severity = Literal["error", "warning"]


class ValidationStatus(str, Enum):
    VERIFIED = "VERIFIED"  # ejecutado en el sandbox, tests superados, requisitos cumplidos
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"  # ejecutado, pero quedan requisitos sin probar
    NOT_EXECUTED = "NOT_EXECUTED"  # solo análisis estático: no se garantiza que funcione
    FAILED = "FAILED"  # hay errores comprobados


class RequirementStatus(str, Enum):
    PASS = "PASS"  # noqa: S105 - estado, no una contraseña
    FAIL = "FAIL"
    PARTIAL = "PARTIAL"
    UNVERIFIED = "UNVERIFIED"


@dataclass(frozen=True)
class SourceFile:
    path: str
    content: str
    language: str  # «python», «bash», «text»...

    @property
    def is_python(self) -> bool:
        return self.language == "python"

    @property
    def module(self) -> str:
        """Nombre importable: «pkg/email_validator.py» → «email_validator»."""
        return self.path.rsplit("/", 1)[-1].removesuffix(".py")

    @property
    def is_test(self) -> bool:
        name = self.path.rsplit("/", 1)[-1]
        return self.is_python and (name.startswith("test_") or name.endswith("_test.py"))


@dataclass(frozen=True)
class Issue:
    type: str  # «syntax_error», «missing_import», «test_framework_mismatch»...
    message: str
    severity: Severity = "error"
    file: str | None = None
    line: int | None = None


@dataclass
class Requirement:
    id: str
    description: str
    type: Literal["structural", "behavioral", "dependency", "testing", "documentation"]
    status: RequirementStatus = RequirementStatus.UNVERIFIED
    evidence: str = ""  # qué se comprobó; vacío = nada


@dataclass(frozen=True)
class ExecutionResult:
    """Resultado REAL del sandbox. Sin este objeto, nada se da por ejecutado."""

    exit_code: int
    tests_passed: int = 0
    tests_failed: int = 0
    tests_errors: int = 0  # errores de pytest al preparar o recoger un test
    duration_seconds: float = 0.0
    timed_out: bool = False
    oom_killed: bool = False
    lint_ran: bool = False  # Ruff se ejecutó en el sandbox (sus hallazgos van como Issue «lint»)
    logs: str = ""

    @property
    def tests_run(self) -> int:
        return self.tests_passed + self.tests_failed + self.tests_errors

    @property
    def succeeded(self) -> bool:
        """Ejecutado sin errores Y con tests superados: lo único que permite VERIFIED."""
        return (
            self.exit_code == 0
            and not self.timed_out
            and not self.oom_killed
            and self.tests_failed == 0
            and self.tests_errors == 0
            and self.tests_passed > 0
        )


@dataclass
class ValidationReport:
    status: ValidationStatus
    files: list[SourceFile]
    issues: list[Issue] = field(default_factory=list)
    requirements: list[Requirement] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)  # comprobación → superada
    test_cases: int = 0
    execution: ExecutionResult | None = None

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def failed_requirements(self) -> list[str]:
        return [r.id for r in self.requirements if r.status == RequirementStatus.FAIL]
