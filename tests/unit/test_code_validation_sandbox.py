"""Cliente del runner y validación con ejecución (ADR-0041, Fase 3), con un runner falso."""

import asyncio
import json
from typing import Any

import httpx
import pytest

from code_validation import ValidationStatus, render
from code_validation.sandbox import SandboxClient, validate_and_execute
from tests.unit.test_code_validation import REQUEST, answer

TOKEN = "t" * 40


def validate_sync(*args: Any) -> Any:
    return asyncio.run(validate_and_execute(*args))


SIMPLE_REQUEST = "Crea una función validar_email que devuelva un booleano, con tests pytest"


class FakeRunner:
    def __init__(self, response: dict[str, Any] | None = None, status: int = 200) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.status = status
        self.response = response or {
            "executed": True, "exit_code": 0, "timed_out": False, "oom_killed": False,
            "duration_seconds": 0.8, "tests": 9, "passed": 9, "failures": 0, "errors": 0,
            "skipped": 0, "phase": "pytest", "output": "9 passed", "error": None, "lint": [],
        }  # fmt: skip

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(request.headers)
        return httpx.Response(self.status, json=self.response)

    def client(self) -> SandboxClient:
        return SandboxClient(
            "http://runner:8100", TOKEN, transport=httpx.MockTransport(self.handler)
        )


def test_successful_execution_is_verified() -> None:
    runner = FakeRunner()
    report = validate_sync(answer(), SIMPLE_REQUEST, runner.client())
    assert report.status == ValidationStatus.VERIFIED
    sent = runner.requests[0]
    assert {f["path"] for f in sent["files"]} == {"email_validator.py", "test_email_validator.py"}
    assert runner.headers[0]["authorization"] == f"Bearer {TOKEN}"
    text = render(report)
    assert "9 tests ejecutados en sandbox: 9 superados, 0 fallidos" in text
    assert "✓ Ruff sin errores" in text


def test_failing_tests_are_a_failure_with_the_reason() -> None:
    runner = FakeRunner()
    runner.response.update(exit_code=1, passed=7, failures=2,
                           output="FAILED test_x.py::test_a - AssertionError")  # fmt: skip
    report = validate_sync(answer(), REQUEST, runner.client())
    assert report.status == ValidationStatus.FAILED
    issue = next(i for i in report.issues if i.type == "test_failure")
    assert "2 de 9" in issue.message and "AssertionError" in issue.message


@pytest.mark.parametrize(
    ("update", "kind"),
    [({"timed_out": True, "exit_code": None}, "timeout"),
     ({"oom_killed": True, "exit_code": -9, "passed": 0, "tests": 0}, "memory_limit"),
     ({"phase": "import", "tests": 0, "passed": 0, "exit_code": 1,
       "output": "ModuleNotFoundError: No module named 'x'"}, "runtime_error")],
)  # fmt: skip
def test_execution_problems_are_errors(update: dict[str, Any], kind: str) -> None:
    runner = FakeRunner()
    runner.response.update(update)
    report = validate_sync(answer(), REQUEST, runner.client())
    assert kind in {i.type for i in report.errors}
    assert report.status == ValidationStatus.FAILED


def test_code_without_tests_that_loads_is_only_partially_verified() -> None:
    runner = FakeRunner()
    runner.response.update(phase="import", tests=0, passed=0, exit_code=0)
    code = "```python\ndef doble(x: int) -> int:\n    return x * 2\n```"
    report = validate_sync(code, "", runner.client())
    assert report.status == ValidationStatus.PARTIALLY_VERIFIED
    assert "sin tests: no se puede verificar el comportamiento" in render(report)


def test_lint_findings_are_mapped_by_severity() -> None:
    runner = FakeRunner()
    runner.response["lint"] = [
        {"code": "F821", "message": "Undefined name `y`", "file": "email_validator.py", "line": 3},
        {"code": "B006", "message": "Mutable default", "file": "email_validator.py", "line": 5},
    ]
    report = validate_sync(answer(), SIMPLE_REQUEST, runner.client())
    lint = {i.message.split(":")[0]: i.severity for i in report.issues if i.type == "lint"}
    assert lint == {"Ruff F821": "error", "Ruff B006": "warning"}
    assert report.status == ValidationStatus.FAILED
    assert report.checks["Ruff sin errores"] is False


@pytest.mark.parametrize("status", [429, 413, 500, 503])
def test_runner_errors_leave_the_report_not_executed(status: int) -> None:
    runner = FakeRunner({"detail": "x"}, status=status)
    report = validate_sync(answer(), SIMPLE_REQUEST, runner.client())
    assert report.status == ValidationStatus.NOT_EXECUTED
    assert "sandbox_unavailable" in {i.type for i in report.issues}


def test_unreachable_runner_is_not_executed() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = SandboxClient("http://runner:8100", TOKEN, transport=httpx.MockTransport(down))
    report = validate_sync(answer(), SIMPLE_REQUEST, client)
    assert report.status == ValidationStatus.NOT_EXECUTED
    assert any("no responde" in i.message for i in report.issues)


def test_without_runner_the_report_says_so() -> None:
    report = validate_sync(answer(), SIMPLE_REQUEST, None)
    assert report.status == ValidationStatus.NOT_EXECUTED
    assert any("sandbox no configurado" in i.message for i in report.issues)


@pytest.mark.parametrize(
    "broken",
    [
        "```python\ndef f(:\n    pass\n```",  # no compila
        "```python\nimport requests\n\nrequests.get('x')\n```",  # dependencia que no hay
        "```python\ndef f():\n    return 1\n",  # bloque sin cerrar
    ],
)
def test_hopeless_code_is_not_sent_to_the_sandbox(broken: str) -> None:
    runner = FakeRunner()
    report = validate_sync(broken, "", runner.client())
    assert runner.requests == []
    assert report.status == ValidationStatus.FAILED


def test_files_the_runner_would_reject_are_not_sent() -> None:
    runner = FakeRunner()
    text = "**app/../x.py**\n```python\nX = 1\n```"
    report = validate_sync(text, "", runner.client())
    assert runner.requests == []
    assert report.status == ValidationStatus.NOT_EXECUTED
