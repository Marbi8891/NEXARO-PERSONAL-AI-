"""Estado final y texto para el usuario. Nunca dice que algo se ejecutó o pasó sin un
ExecutionResult real."""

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
    if not report.execution.succeeded:
        return ValidationStatus.FAILED
    if all(r.status == RequirementStatus.PASS for r in report.requirements):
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
        else:
            total = execution.tests_passed + execution.tests_failed
            lines.append(
                f"{'✓' if execution.succeeded else '✗'} {total} tests ejecutados en "
                f"sandbox: {execution.tests_passed} superados, "
                f"{execution.tests_failed} fallidos"
            )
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
