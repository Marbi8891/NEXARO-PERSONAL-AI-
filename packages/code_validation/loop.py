"""Bucle de autocorrección (ADR-0041, Fase 4): generar → validar → errores estructurados →
corregir → revalidar, con tope de intentos.

El modelo se inyecta (`Generate`): el bucle no sabe de Ollama ni del gateway. Las correcciones
piden el MISMO modelo que generó (continuidad: no se cambia a un modelo general a mitad del ciclo).

Reglas que el bucle comprueba por código, no solo pide en el prompt:
- un test que existía no puede desaparecer ni bajar el número de casos (no se borran tests para
  que pasen);
- si una corrección devuelve lo mismo que un intento anterior, se para (no hay progreso);
- si el prompt de corrección no cabe en el presupuesto de contexto, se para y se dice, en vez de
  corregir sobre texto recortado;
- se entrega el MEJOR intento, no necesariamente el último.
"""

import ast
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ai_gateway.schemas import ChatMessage
from code_validation.parser import parse_answer
from code_validation.sandbox import SandboxClient, validate_and_execute
from code_validation.schemas import (
    Issue,
    RequirementStatus,
    SourceFile,
    ValidationReport,
    ValidationStatus,
)


@dataclass(frozen=True)
class Generation:
    content: str
    model: str
    truncated: bool = False  # el proveedor cortó por longitud (done_reason == "length")


# (mensajes, modelo a mantener o None) → respuesta del modelo
Generate = Callable[[list[ChatMessage], str | None], Awaitable[Generation]]

_RANK = {
    ValidationStatus.VERIFIED: 0,
    ValidationStatus.PARTIALLY_VERIFIED: 1,
    ValidationStatus.NOT_EXECUTED: 2,
    ValidationStatus.FAILED: 3,
}
MAX_LOG_CHARS = 1_500  # de la salida de pytest, lo que entra en el prompt de corrección

CORRECTION_RULES = """Corrige el código según los errores comprobados que se listan en JSON.
Reglas obligatorias:
1. Identifica la causa exacta de cada error antes de cambiar nada.
2. Corrige TODOS los errores listados.
3. No introduzcas errores nuevos ni cambies lo que ya funciona.
4. Mantén todos los requisitos de la petición original.
5. No elimines tests ni casos para que pasen.
6. No debilites las validaciones ni las aserciones.
7. No cambies el framework de tests pedido.
8. Devuelve COMPLETOS los archivos que cambies, cada uno con su nombre en negrita
   (p. ej. **archivo.py**) seguido de su bloque ```python. No uses «...» ni omitas partes.
9. No afirmes que los tests pasan: NEXARO los ejecuta y lo comprueba."""


@dataclass
class Attempt:
    number: int
    model: str | None
    files: list[SourceFile]
    report: ValidationReport
    changed_files: list[str] = field(default_factory=list)  # vacío en el primer intento
    generation_seconds: float = 0.0
    validation_seconds: float = 0.0

    @property
    def status(self) -> ValidationStatus:
        return self.report.status

    def summary(self) -> dict[str, object]:
        """Lo que se guarda y se muestra de cada intento (sin el contenido de los archivos)."""
        return {
            "attempt": self.number,
            "model": self.model,
            "status": self.status.value,
            "files": [f.path for f in self.files],
            "changed_files": self.changed_files,
            "errors": [_issue_dict(i) for i in self.report.errors],
            "requirements_failed": self.report.failed_requirements,
            "tests_passed": self.report.execution.tests_passed if self.report.execution else None,
            "tests_failed": (
                self.report.execution.tests_failed + self.report.execution.tests_errors
                if self.report.execution
                else None
            ),
            "generation_seconds": round(self.generation_seconds, 3),
            "validation_seconds": round(self.validation_seconds, 3),
        }


@dataclass
class CorrectionResult:
    attempts: list[Attempt]
    best: Attempt
    stop_reason: str  # «verified», «no_errors», «max_attempts», «no_progress», «context_budget»...

    @property
    def report(self) -> ValidationReport:
        return self.best.report

    @property
    def corrected(self) -> bool:
        """La autocorrección arregló algo: el primer intento fallaba y el entregado no."""
        first = self.attempts[0].status
        return first == ValidationStatus.FAILED and self.best.status != ValidationStatus.FAILED


def _issue_dict(issue: Issue) -> dict[str, object]:
    data: dict[str, object] = {"type": issue.type, "message": issue.message}
    if issue.file:
        data["file"] = issue.file
    if issue.line:
        data["line"] = issue.line
    return data


def _test_functions(files: list[SourceFile]) -> set[str]:
    """«archivo::test» de cada test (también métodos de clases Test*)."""
    names: set[str] = set()
    for file in files:
        if not file.is_test:
            continue
        try:
            tree = ast.parse(file.content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test"
            ):
                names.add(f"{file.module}::{node.name}")
    return names


def regression_issues(previous: Attempt, files: list[SourceFile], cases: int) -> list[Issue]:
    """Tests que desaparecen o casos que bajan respecto al intento anterior: error, aunque ahora
    «pase». Un test que el validador marcó como inválido sí se puede rehacer: por eso solo cuenta
    si el intento anterior no tenía errores de estructura en sus tests."""
    if {"test_framework_mismatch", "test_implementation_mismatch"} & {
        i.type for i in previous.report.errors
    }:
        return []
    issues: list[Issue] = []
    removed = sorted(_test_functions(previous.files) - _test_functions(files))
    if removed:
        issues.append(
            Issue("tests_removed", f"La corrección eliminó tests existentes: {', '.join(removed)}")
        )
    if cases < previous.report.test_cases:
        issues.append(
            Issue(
                "tests_removed",
                f"La corrección bajó los casos de test de {previous.report.test_cases} a {cases}",
            )
        )
    return issues


def feedback(attempt: Attempt) -> dict[str, object]:
    """Contexto estructurado del §8 del encargo: qué falló, dónde y qué requisitos no se cumplen."""
    report = attempt.report
    data: dict[str, object] = {
        "attempt": attempt.number,
        "validation_status": "failed" if report.status == ValidationStatus.FAILED else "passed",
        "errors": [_issue_dict(i) for i in report.errors],
        "requirements_failed": [
            {"id": r.id, "description": r.description, "evidence": r.evidence}
            for r in report.requirements
            if r.status == RequirementStatus.FAIL
        ],
    }
    if report.execution is not None and report.execution.logs:
        data["test_output"] = report.execution.logs[-MAX_LOG_CHARS:]
    return data


def _fence_language(file: SourceFile) -> str:
    return "python" if file.is_python else ""


def render_files(files: list[SourceFile]) -> str:
    return "\n\n".join(
        f"**{f.path}**\n```{_fence_language(f)}\n{f.content.rstrip()}\n```" for f in files
    )


def correction_messages(request: str, attempt: Attempt) -> list[ChatMessage]:
    failing = sorted({i.file for i in attempt.report.errors if i.file})
    target = (
        f"Archivos con errores: {', '.join(failing)}. Devuelve solo los archivos que cambies."
        if failing
        else "Devuelve solo los archivos que cambies."
    )
    user = (
        f"Petición original:\n{request}\n\n"
        f"Archivos actuales (intento {attempt.number}):\n\n{render_files(attempt.files)}\n\n"
        f"Errores comprobados (JSON):\n```json\n"
        f"{json.dumps(feedback(attempt), ensure_ascii=False, indent=1)}\n```\n\n{target}"
    )
    return [
        ChatMessage(role="system", content=CORRECTION_RULES),
        ChatMessage(role="user", content=user),
    ]


def merge(
    previous: list[SourceFile], returned: list[SourceFile]
) -> tuple[list[SourceFile], list[str]]:
    """Los archivos devueltos sustituyen a los del mismo nombre; los no devueltos se conservan.
    Un bloque sin nombre («snippet_N.py») se aplica al único archivo de código si solo hay uno."""
    by_path = {f.path: f for f in previous}
    changed: list[str] = []
    for file in returned:
        path = file.path
        if path.startswith("snippet_") and path not in by_path:
            code = [p for p in by_path if not by_path[p].is_test and by_path[p].is_python]
            if len(code) == 1:
                path = code[0]
        if by_path.get(path) is None or by_path[path].content != file.content:
            changed.append(path)
        by_path[path] = SourceFile(path, file.content, file.language)
    return list(by_path.values()), changed


def assemble(files: list[SourceFile], answer: str) -> str:
    """Respuesta completa a validar: los archivos fusionados más la prosa y los comandos de la
    respuesta (para los requisitos de documentación y las afirmaciones del modelo)."""
    parsed = parse_answer(answer)
    commands = "\n".join(f"```bash\n{c.rstrip()}\n```" for c in parsed.commands)
    return f"{render_files(files)}\n\n{parsed.prose.strip()}\n{commands}".rstrip() + "\n"


def _best(attempts: list[Attempt]) -> Attempt:
    # Mejor estado; a igualdad, menos errores; a igualdad, el más reciente.
    return min(reversed(attempts), key=lambda a: (_RANK[a.status], len(a.report.errors)))


async def correct(
    request: str,
    answer: str,
    model: str | None,
    generate: Generate,
    *,
    client: SandboxClient | None = None,
    truncated: bool = False,
    max_retries: int = 2,
    max_prompt_chars: int = 12_000,
    generation_seconds: float = 0.0,
) -> CorrectionResult:
    """`answer`: primera respuesta del modelo (`model`). Hace como mucho `max_retries`
    correcciones (1 + max_retries intentos). `max_prompt_chars`: presupuesto del prompt de
    corrección; con num_ctx 4096 y la salida reservada, más texto se recortaría."""
    attempts: list[Attempt] = []
    commands_source = answer  # la respuesta que trae la prosa y los comandos de ejecución
    current_answer = answer
    changed: list[str] = []
    produced_by = model  # modelo que escribió el intento actual
    stop = "max_attempts"
    for number in range(1, max_retries + 2):
        started = time.monotonic()
        report = await validate_and_execute(current_answer, request, client, truncated=truncated)
        if attempts:
            extra = regression_issues(attempts[-1], report.files, report.test_cases)
            if extra:
                report.issues.extend(extra)
                report.status = ValidationStatus.FAILED
        attempt = Attempt(
            number, produced_by, report.files, report, changed, generation_seconds,
            time.monotonic() - started,
        )  # fmt: skip
        attempts.append(attempt)
        if report.status == ValidationStatus.VERIFIED:
            stop = "verified"
            break
        if report.status != ValidationStatus.FAILED:
            stop = "no_errors"  # parcial o sin ejecutar: no hay error comprobado que corregir
            break
        if number == max_retries + 1:
            break
        messages = correction_messages(request, attempt)
        if sum(len(m.content) for m in messages) > max_prompt_chars:
            stop = "context_budget"
            break
        started = time.monotonic()
        generation = await generate(messages, model)
        generation_seconds = time.monotonic() - started
        returned = parse_answer(generation.content).files
        if not returned:
            stop = "no_code_returned"
            break
        files, changed = merge(attempt.files, returned)
        if not changed or any(
            {f.path: f.content for f in files} == {f.path: f.content for f in a.files}
            for a in attempts
        ):
            stop = "no_progress"
            break
        if parse_answer(generation.content).commands:
            commands_source = generation.content
        current_answer = assemble(files, commands_source)
        truncated = generation.truncated
        produced_by = generation.model
        model = model or generation.model  # sin modelo inicial, se fija el primero que corrige
    return CorrectionResult(attempts, _best(attempts), stop)
