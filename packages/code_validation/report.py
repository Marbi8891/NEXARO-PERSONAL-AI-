"""Estado final y texto para el usuario. Nunca dice que algo se ejecutó o pasó sin un
ExecutionResult real."""

from typing import Any

from code_validation.schemas import RequirementStatus, ValidationReport, ValidationStatus

_LABELS = {
    ValidationStatus.VERIFIED: "VERIFIED",
    ValidationStatus.PARTIALLY_VERIFIED: "PARTIALLY VERIFIED",
    ValidationStatus.NOT_EXECUTED: "NOT EXECUTED",
    ValidationStatus.FAILED: "FAILED",
}
_REQ_MARK = {
    RequirementStatus.PASS: "✓",
    RequirementStatus.FAIL: "✗",
    RequirementStatus.PARTIAL: "~",
    RequirementStatus.UNVERIFIED: "?",
}


def decide_status(report: ValidationReport) -> ValidationStatus:
    if report.errors or report.failed_requirements:
        return ValidationStatus.FAILED
    if report.execution is None:
        return ValidationStatus.NOT_EXECUTED
    # Los fallos de ejecución ya son errores (timeout, memoria, tests, error al cargar). Aquí
    # solo queda una ejecución limpia: VERIFIED si hubo tests superados y todo requisito es PASS.
    if report.execution.succeeded and all(
        r.status == RequirementStatus.PASS for r in report.requirements
    ):
        return ValidationStatus.VERIFIED
    return ValidationStatus.PARTIALLY_VERIFIED


def render(report: ValidationReport) -> str:
    lines = ["VALIDACIÓN DEL CÓDIGO", "", f"Estado: {_LABELS[report.status]}", ""]
    for name, passed in report.checks.items():
        lines.append(f"{'✓' if passed else '✗'} {name}")
    if report.test_cases:
        lines.append(
            f"• {report.test_cases} casos de test encontrados (sin ejecutar)"
            if report.execution is None
            else f"• {report.test_cases} casos de test definidos"
        )
    execution = report.execution
    if execution is not None:
        if execution.timed_out:
            lines.append("✗ Ejecución cortada por tiempo límite en el sandbox")
        elif execution.oom_killed:
            lines.append("✗ Ejecución detenida por el límite de memoria del sandbox")
        elif execution.tests_run:
            failed = execution.tests_failed + execution.tests_errors
            lines.append(
                f"{'✓' if execution.succeeded else '✗'} {execution.tests_run} tests ejecutados en "
                f"sandbox: {execution.tests_passed} superados, {failed} fallidos"
            )
        else:
            lines.append(
                f"{'✓' if execution.exit_code == 0 else '✗'} Módulos cargados en el sandbox "
                "(sin tests: no se puede verificar el comportamiento)"
            )
        lines.append(f"• Ejecución en sandbox Docker: {execution.duration_seconds:.1f} s")
    if report.requirements:
        lines += ["", "Requisitos:"]
        lines += [
            f"{_REQ_MARK[r.status]} {r.id} {r.description} — {r.status.value}"
            + (f" ({r.evidence})" if r.evidence else "")
            for r in report.requirements
        ]
    if report.issues:
        lines += ["", "Problemas:"]
        for issue in report.issues:
            where = issue.file or ""
            if issue.line:
                where += f":{issue.line}"
            prefix = "✗" if issue.severity == "error" else "!"
            lines.append(f"{prefix} {issue.message}" + (f" [{where}]" if where else ""))
    if report.status == ValidationStatus.NOT_EXECUTED:
        lines += [
            "",
            "El código ha sido revisado estáticamente, pero no se ha ejecutado.",
            "No se puede garantizar que funcione.",
        ]
    return "\n".join(lines)


def to_dict(report: ValidationReport) -> dict[str, Any]:
    """Informe para la API y la base de datos. Los logs de ejecución van aparte (son largos)."""
    execution = report.execution
    return {
        "status": report.status.value,
        "checks": report.checks,
        "test_cases": report.test_cases,
        "requirements": [
            {
                "id": r.id,
                "description": r.description,
                "type": r.type,
                "status": r.status.value,
                "evidence": r.evidence,
            }
            for r in report.requirements
        ],
        "issues": [
            {
                "type": i.type,
                "message": i.message,
                "severity": i.severity,
                "file": i.file,
                "line": i.line,
            }
            for i in report.issues
        ],
        "execution": None
        if execution is None
        else {
            "exit_code": execution.exit_code,
            "tests_passed": execution.tests_passed,
            "tests_failed": execution.tests_failed + execution.tests_errors,
            "duration_seconds": execution.duration_seconds,
            "timed_out": execution.timed_out,
            "oom_killed": execution.oom_killed,
            "lint_ran": execution.lint_ran,
        },
        "text": render(report),
    }
