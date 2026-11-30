"""Cliente del servicio nexaro-runner y validación con ejecución (ADR-0041, Fase 3).

El backend nunca ejecuta código ni habla con Docker: envía los archivos al runner por HTTP. Si
el runner no está configurado o no responde, el informe queda en NOT_EXECUTED y lo dice.
"""

import re
from dataclasses import dataclass, field

import httpx

from code_validation.engine import validate
from code_validation.schemas import ExecutionResult, Issue, SourceFile, ValidationReport

# Igual que el runner (apps/runner/nexaro_runner/main.py): así no se envía lo que rechazaría.
_SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]{1,121}$")
_SAFE_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
# Además del código, la configuración que pytest lee (pytest.ini, pyproject.toml...).
SENDABLE = (".py", ".txt", ".json", ".toml", ".cfg", ".ini")
# Con estos errores ejecutar no aporta nada: el resultado ya se sabe (no compila, falta una
# dependencia que el sandbox no tiene o la respuesta está cortada).
BLOCKING = frozenset({"syntax_error", "indentation_error", "missing_dependency",
                      "truncated_output", "unclosed_code_block", "no_code"})  # fmt: skip
# Ruff: lo que con seguridad rompe al ejecutar es error; el resto, aviso.
_LINT_ERRORS = ("E9", "F821", "F822", "F823", "F632")
OVERHEAD_SECONDS = 45  # Ruff + arranque y borrado del contenedor


@dataclass
class SandboxOutcome:
    execution: ExecutionResult | None
    issues: list[Issue] = field(default_factory=list)


def _unavailable(reason: str) -> SandboxOutcome:
    return SandboxOutcome(
        None, [Issue("sandbox_unavailable", f"No se ejecutó: {reason}", "warning")]
    )


def _lint_issue(item: dict[str, object]) -> Issue:
    code = str(item.get("code") or "")
    line = item.get("line")
    return Issue(
        "lint",
        f"Ruff {code}: {item.get('message', '')}",
        "error" if code.startswith(_LINT_ERRORS) else "warning",
        str(item.get("file") or "") or None,
        line if isinstance(line, int) else None,
    )


class SandboxClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout_seconds: int = 30,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout_seconds
        self._transport = transport

    async def execute(self, files: list[SourceFile], *, lint: bool = True) -> SandboxOutcome:
        paths = [f.path.replace("\\", "/") for f in files]
        bad = [
            p
            for p in paths
            if not _SAFE_PATH.match(p) or not all(_SAFE_PART.match(x) for x in p.split("/"))
        ]
        if bad:
            return _unavailable(f"nombre de archivo no admitido por el sandbox ({bad[0][:60]!r})")
        body = {
            "files": [{"path": p, "content": f.content} for p, f in zip(paths, files, strict=True)],
            "timeout_seconds": self._timeout,
            "lint": lint,
        }
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout + OVERHEAD_SECONDS,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    "/run", json=body, headers={"Authorization": f"Bearer {self._token}"}
                )
        except httpx.HTTPError as exc:
            return _unavailable(f"el sandbox no responde ({type(exc).__name__})")
        if response.status_code == 429:
            return _unavailable("el sandbox está ocupado")
        if response.status_code == 413:
            return _unavailable("los archivos superan el tamaño máximo del sandbox")
        if response.status_code != 200:
            return _unavailable(f"el sandbox respondió {response.status_code}")
        data = response.json()
        if not data.get("executed"):
            return _unavailable(
                str(data.get("error") or "el sandbox no pudo preparar los archivos")
            )
        lint_items = data.get("lint") or []
        exit_code = data.get("exit_code")
        execution = ExecutionResult(
            exit_code=exit_code if isinstance(exit_code, int) else -1,
            tests_passed=int(data.get("passed", 0)),
            tests_failed=int(data.get("failures", 0)),
            tests_errors=int(data.get("errors", 0)),
            duration_seconds=float(data.get("duration_seconds", 0.0)),
            timed_out=bool(data.get("timed_out")),
            oom_killed=bool(data.get("oom_killed")),
            lint_ran=lint,
            logs=str(data.get("output") or data.get("error") or ""),
        )
        return SandboxOutcome(execution, [_lint_issue(i) for i in lint_items])


async def validate_and_execute(
    answer: str,
    request: str = "",
    client: SandboxClient | None = None,
    *,
    truncated: bool = False,
) -> ValidationReport:
    """Validación estática y, si tiene sentido y hay sandbox, ejecución real."""
    report = validate(answer, request, truncated=truncated)
    if client is None:
        return validate(
            answer,
            request,
            truncated=truncated,
            extra_issues=[
                Issue("sandbox_unavailable", "No se ejecutó: sandbox no configurado", "warning")
            ],
        )
    if not any(f.is_python for f in report.files) or {i.type for i in report.errors} & BLOCKING:
        return report
    outcome = await client.execute([f for f in report.files if f.path.endswith(SENDABLE)])
    return validate(
        answer,
        request,
        truncated=truncated,
        execution=outcome.execution,
        extra_issues=outcome.issues,
    )
