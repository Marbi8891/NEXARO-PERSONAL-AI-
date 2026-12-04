"""Punto de entrada: una respuesta del modelo (y la petición original) → ValidationReport.

Fase 2: solo análisis estático. `execution` lo aportará el sandbox (Fase 3); sin él, el
estado máximo es NOT_EXECUTED.
"""

from code_validation.claims import check_claims
from code_validation.completeness import check_completeness
from code_validation.parser import parse_answer
from code_validation.python_static import analyze
from code_validation.report import decide_status
from code_validation.requirements import (
    Evidence,
    build_requirements,
    expected_files,
    requested_framework,
)
from code_validation.schemas import (
    ExecutionResult,
    Issue,
    ValidationReport,
    ValidationStatus,
)
from code_validation.tests_check import check_tests

# Módulos de terceros de la imagen del sandbox (Fase 3). Cualquier otro import es una
# dependencia que no se podrá instalar: se informa antes de intentar ejecutar.
SANDBOX_MODULES = frozenset({"pytest"})
_IMPORT_ISSUES = frozenset({"missing_import", "missing_dependency", "undefined_name"})
_COMPLETENESS_ISSUES = frozenset(
    {
        "truncated_output",
        "unclosed_code_block",
        "missing_file",
        "empty_file",
        "omission_marker",
        "incomplete_ending",
        "placeholder",
        "no_code",
    }
)
_TEST_ISSUES = frozenset({"test_framework_mismatch", "test_implementation_mismatch", "no_tests"})


def validate(
    answer: str,
    request: str = "",
    *,
    truncated: bool = False,
    files_expected: list[str] | None = None,
    execution: ExecutionResult | None = None,
    available: frozenset[str] = SANDBOX_MODULES,
) -> ValidationReport:
    parsed = parse_answer(answer)
    expected = list(dict.fromkeys([*(files_expected or []), *expected_files(request)]))
    issues: list[Issue] = check_completeness(
        answer, parsed, truncated=truncated, expected_files=expected
    )
    if not parsed.files:
        issues.append(Issue("no_code", "La respuesta no contiene código"))

    python = [f for f in parsed.files if f.is_python]
    for other in sorted({f.language for f in parsed.files if not f.is_python}):
        issues.append(
            Issue("unsupported_language", f"Sin validador para «{other}»: no verificado", "warning")
        )
    local = {f.module for f in python}
    analyses = [analyze(f, local - {f.module}, available) for f in python]
    for analysis in analyses:
        issues.extend(analysis.issues)
    tests = [a for a in analyses if a.file.is_test]
    implementation = [a for a in analyses if not a.file.is_test]
    summary = check_tests(tests, implementation, requested_framework(request))
    issues.extend(summary.issues)
    issues.extend(check_claims(parsed.prose, execution))
    if execution is not None and not execution.succeeded:
        detail = (
            "tiempo límite superado"
            if execution.timed_out
            else f"{execution.tests_failed} tests fallidos (código de salida {execution.exit_code})"
        )
        issues.append(Issue("test_failure", f"Ejecución en sandbox: {detail}"))

    requirements = build_requirements(
        request, Evidence(parsed, implementation, tests, summary, execution)
    )
    kinds = {i.type for i in issues if i.severity == "error"}
    checks: dict[str, bool] = {}
    if python:
        checks["Sintaxis Python correcta"] = not kinds & {"syntax_error", "indentation_error"}
        checks["Imports verificados"] = not kinds & _IMPORT_ISSUES
        checks["Expresiones regulares compilan"] = "regex_error" not in kinds
    if tests:
        checks["Estructura de los tests"] = not kinds & _TEST_ISSUES
    checks["Respuesta completa"] = not kinds & _COMPLETENESS_ISSUES

    report = ValidationReport(
        status=ValidationStatus.NOT_EXECUTED,
        files=parsed.files,
        issues=issues,
        requirements=requirements,
        checks=checks,
        test_cases=summary.cases,
        execution=execution,
    )
    report.status = decide_status(report)
    return report
