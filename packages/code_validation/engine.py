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
_EXECUTION_ISSUES = frozenset({"timeout", "memory_limit", "test_failure", "runtime_error"})


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:200] if lines else "sin salida"


def _execution_issues(execution: ExecutionResult) -> list[Issue]:
    if execution.timed_out:
        return [Issue("timeout", "La ejecución superó el tiempo límite del sandbox")]
    if execution.oom_killed:
        return [Issue("memory_limit", "La ejecución superó el límite de memoria del sandbox")]
    if execution.tests_run:
        failed = execution.tests_failed + execution.tests_errors
        if failed or execution.exit_code != 0:
            return [
                Issue(
                    "test_failure",
                    f"{failed} de {execution.tests_run} tests fallidos en el sandbox "
                    f"(código de salida {execution.exit_code}): {_last_line(execution.logs)}",
                )
            ]
        return []
    if execution.exit_code != 0:
        return [
            Issue(
                "runtime_error",
                f"El código falla al cargarse en el sandbox: {_last_line(execution.logs)}",
            )
        ]
    return []


def validate(
    answer: str,
    request: str = "",
    *,
    truncated: bool = False,
    files_expected: list[str] | None = None,
    execution: ExecutionResult | None = None,
    available: frozenset[str] = SANDBOX_MODULES,
    extra_issues: list[Issue] | None = None,
) -> ValidationReport:
    """`extra_issues`: hallazgos de fuera del análisis estático (Ruff en el sandbox, sandbox no
    disponible)."""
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
    issues.extend(extra_issues or [])
    if execution is not None:
        issues.extend(_execution_issues(execution))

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
    if execution is not None and execution.lint_ran:
        checks["Ruff sin errores"] = "lint" not in kinds
    if execution is not None:
        checks["Ejecución en sandbox sin errores"] = not kinds & _EXECUTION_ISSUES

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
