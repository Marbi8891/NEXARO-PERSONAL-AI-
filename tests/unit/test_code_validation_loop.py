"""Bucle de autocorrección (ADR-0041, Fase 4) con un modelo guionizado.

Numeración «§16.N»: casos mínimos del encargo (11-13 y 20)."""

import asyncio
import json
from typing import Any

from ai_gateway.schemas import ChatMessage
from code_validation import ValidationStatus
from code_validation.loop import CorrectionResult, Generation, correct, merge
from code_validation.schemas import SourceFile
from tests.unit.test_code_validation import IMPLEMENTATION, REQUEST, TESTS, answer
from tests.unit.test_code_validation_sandbox import FakeRunner

CODER = "qwen2.5-coder:3b"
BROKEN = IMPLEMENTATION.replace("import re\n", "")  # NameError: re


class ScriptedModel:
    def __init__(self, *replies: str, truncated: bool = False) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[list[ChatMessage], str | None]] = []
        self.truncated = truncated

    async def __call__(self, messages: list[ChatMessage], model: str | None) -> Generation:
        self.calls.append((messages, model))
        return Generation(self.replies.pop(0), model or "otro", self.truncated)


def fixed(content: str = IMPLEMENTATION, path: str = "email_validator.py") -> str:
    return f"Corregido:\n\n**{path}**\n```python\n{content}```\n"


def run(first: str, model: ScriptedModel, **kwargs: Any) -> CorrectionResult:
    return asyncio.run(correct(REQUEST, first, CODER, model, **kwargs))


# §16.11 — autocorrección exitosa
def test_missing_import_is_corrected_in_one_retry() -> None:
    model = ScriptedModel(fixed())
    result = run(answer(implementation=BROKEN), model)
    assert [a.status for a in result.attempts] == [
        ValidationStatus.FAILED,
        ValidationStatus.NOT_EXECUTED,  # sin sandbox: corregido, pero no ejecutado
    ]
    assert result.stop_reason == "no_errors" and result.corrected
    assert result.best.number == 2 and result.best.changed_files == ["email_validator.py"]
    # El archivo de tests que no se devolvió se conserva intacto.
    tests = next(f for f in result.best.files if f.path == "test_email_validator.py")
    assert tests.content.strip() == TESTS.strip()


def test_correction_prompt_is_structured_and_keeps_the_model() -> None:
    model = ScriptedModel(fixed())
    run(answer(implementation=BROKEN), model)
    messages, kept = model.calls[0]
    assert kept == CODER  # la corrección no cambia de modelo
    assert "No elimines tests" in messages[0].content
    prompt = messages[1].content
    assert REQUEST in prompt and "**test_email_validator.py**" in prompt
    payload = json.loads(prompt.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert payload["attempt"] == 1 and payload["validation_status"] == "failed"
    error = payload["errors"][0]
    assert error["type"] == "missing_import" and error["file"] == "email_validator.py"
    assert error["line"] == 2  # sin «import re», el primer uso está en la línea 2
    assert "Archivos con errores: email_validator.py" in prompt


def test_correction_reaches_verified_with_the_sandbox() -> None:
    runner = FakeRunner()
    model = ScriptedModel(fixed())
    request = "Crea una función validar_email que devuelva un booleano, con tests pytest"
    result = asyncio.run(
        correct(request, answer(implementation=BROKEN), CODER, model, client=runner.client())
    )
    assert result.stop_reason == "verified"
    assert result.report.status == ValidationStatus.VERIFIED
    # Un import faltante no bloquea la ejecución (cuesta ~1 s y da la traza real); el error
    # estático basta para que el intento 1 sea FAILED aunque el runner falso diga que pasa.
    assert len(runner.requests) == 2
    assert result.attempts[0].status == ValidationStatus.FAILED


def test_failed_execution_output_reaches_the_correction_prompt() -> None:
    runner = FakeRunner()
    runner.response.update(
        exit_code=1,
        passed=8,
        failures=1,
        output="FAILED test_email_validator.py::test_invalidos[a@b]",
    )
    model = ScriptedModel(fixed(IMPLEMENTATION.replace("{2,}", "{3,}")))
    asyncio.run(correct(REQUEST, answer(), CODER, model, client=runner.client(), max_retries=1))
    payload = model.calls[0][0][1].content
    assert "test_failure" in payload and "test_invalidos[a@b]" in payload


# §16.12 y §16.13 — autocorrección fallida y máximo de reintentos
def test_max_attempts_is_respected_and_the_report_stays_failed() -> None:
    still_broken = [fixed(BROKEN + f"\n\nVERSION = {n}\n") for n in range(5)]
    model = ScriptedModel(*still_broken)
    result = run(answer(implementation=BROKEN), model, max_retries=2)
    assert len(result.attempts) == 3 and len(model.calls) == 2
    assert result.stop_reason == "max_attempts"
    assert result.report.status == ValidationStatus.FAILED and not result.corrected


def test_without_retries_there_is_a_single_attempt() -> None:
    model = ScriptedModel()
    result = run(answer(implementation=BROKEN), model, max_retries=0)
    assert len(result.attempts) == 1 and model.calls == []


def test_valid_code_is_not_sent_back_to_the_model() -> None:
    model = ScriptedModel()
    result = run(answer(), model)
    assert model.calls == [] and result.stop_reason == "no_errors"


# §16.20 — el modelo elimina tests para evitar errores
def test_removing_tests_is_an_error_even_if_everything_else_passes() -> None:
    fewer = (
        "import pytest\n\nfrom email_validator import validar_email\n\n\n"
        "@pytest.mark.parametrize('email', ['a@b.com'])\ndef test_validos(email):\n"
        "    assert validar_email(email) is True\n"
    )
    first = answer(implementation=BROKEN)
    model = ScriptedModel(fixed() + "\n" + fixed(fewer, "test_email_validator.py"), fixed())
    result = run(first, model, max_retries=1)
    second = result.attempts[1]
    messages = [i.message for i in second.report.issues if i.type == "tests_removed"]
    assert any("test_invalidos" in m for m in messages)
    assert any("de 9 a 1" in m for m in messages)
    assert second.status == ValidationStatus.FAILED


def test_rewriting_invalid_tests_is_allowed() -> None:
    """unittest cuando se pidió pytest: rehacer los tests cambia sus nombres y es correcto."""
    unittest_tests = (
        "import unittest\n\nfrom email_validator import validar_email\n\n\n"
        "class TestEmail(unittest.TestCase):\n    def test_ok(self):\n"
        "        self.assertTrue(validar_email('a@b.com'))\n"
    )
    model = ScriptedModel(fixed(TESTS, "test_email_validator.py"))
    result = run(answer(tests=unittest_tests), model)
    assert "tests_removed" not in {i.type for i in result.best.report.issues}
    assert result.best.status == ValidationStatus.NOT_EXECUTED


# Bucles sin fin y entregas parciales
def test_same_code_again_stops_without_progress() -> None:
    model = ScriptedModel(fixed(BROKEN), fixed(BROKEN))
    result = run(answer(implementation=BROKEN), model, max_retries=3)
    assert result.stop_reason == "no_progress" and len(model.calls) == 1


def test_returning_to_a_previous_version_also_stops() -> None:
    other = BROKEN + "\n\nX = 1\n"
    model = ScriptedModel(fixed(other), fixed(BROKEN))
    result = run(answer(implementation=BROKEN), model, max_retries=3)
    assert result.stop_reason == "no_progress" and len(model.calls) == 2


def test_context_budget_stops_instead_of_correcting_on_cut_text() -> None:
    model = ScriptedModel(fixed())
    result = run(answer(implementation=BROKEN), model, max_prompt_chars=500)
    assert result.stop_reason == "context_budget" and model.calls == []


def test_answer_without_code_stops() -> None:
    model = ScriptedModel("Lo siento, no puedo.")
    result = run(answer(implementation=BROKEN), model)
    assert result.stop_reason == "no_code_returned"


def test_truncated_correction_is_detected() -> None:
    model = ScriptedModel(fixed(), truncated=True)
    result = run(answer(implementation=BROKEN), model, max_retries=1)
    assert "truncated_output" in {i.type for i in result.attempts[1].report.errors}


def test_the_best_attempt_is_delivered_when_later_ones_get_worse() -> None:
    worse = BROKEN.replace("return False", "return falso")  # dos errores
    worst = worse.replace("_PATRON.fullmatch", "PATRON.fullmatch")  # tres errores
    model = ScriptedModel(fixed(worse), fixed(worst))
    result = run(answer(implementation=BROKEN), model, max_retries=2)
    assert [len(a.report.errors) for a in result.attempts] == [1, 2, 3]
    assert result.best.number == 1


def test_attempt_summary_is_serializable_and_has_no_code() -> None:
    model = ScriptedModel(fixed())
    result = run(answer(implementation=BROKEN), model)
    summaries = [a.summary() for a in result.attempts]
    text = json.dumps(summaries, ensure_ascii=False)
    assert "def validar_email" not in text
    assert summaries[0]["errors"][0]["type"] == "missing_import"  # type: ignore[index]
    assert summaries[1]["model"] == CODER and summaries[1]["changed_files"] == [
        "email_validator.py"
    ]


def test_unnamed_block_replaces_the_only_implementation_file() -> None:
    previous = [
        SourceFile("email_validator.py", BROKEN, "python"),
        SourceFile("test_email_validator.py", TESTS, "python"),
    ]
    merged, changed = merge(previous, [SourceFile("snippet_1.py", IMPLEMENTATION, "python")])
    assert changed == ["email_validator.py"]
    assert {f.path for f in merged} == {"email_validator.py", "test_email_validator.py"}
