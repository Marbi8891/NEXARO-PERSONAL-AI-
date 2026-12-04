"""Code Validation Engine, Fase 2 (ADR-0041): validación estática, sin ejecutar código.

Numeración «§16.N»: casos mínimos del encargo. Los de ejecución, sandbox y autocorrección
(8-13, 16, 17, 20) llegan con las fases 3 y 4."""

import pytest

from code_validation import (
    ExecutionResult,
    RequirementStatus,
    ValidationStatus,
    render,
    validate,
)
from code_validation.parser import parse_answer

REQUEST = (
    "Crea una función validar_email en Python. No utilices librerías externas. Recibe un string "
    "y devuelve un booleano. Gestiona tipos incorrectos. Crea tests con pytest con al menos 8 "
    "casos. Separa el código en archivos y explica cómo ejecutar los tests."
)

IMPLEMENTATION = """import re

_PATRON = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\\.[A-Za-z0-9-]+)*\\.[A-Za-z]{2,}")


def validar_email(email: object) -> bool:
    if not isinstance(email, str):
        return False
    return _PATRON.fullmatch(email) is not None
"""

TESTS = """import pytest

from email_validator import validar_email


@pytest.mark.parametrize("email", ["a@b.com", "x.y@dominio.es", "n+1@sub.dom.org"])
def test_validos(email):
    assert validar_email(email) is True


@pytest.mark.parametrize("email", ["", "sin-arroba.com", "a@b", "@b.com", 3, None])
def test_invalidos(email):
    assert validar_email(email) is False
"""


def answer(implementation: str = IMPLEMENTATION, tests: str = TESTS, tail: str = "") -> str:
    return (
        f"**email_validator.py**\n```python\n{implementation}```\n\n"
        f"**test_email_validator.py**\n```python\n{tests}```\n\n"
        f"Para ejecutar:\n```bash\npython -m pytest -q\n```\n{tail}"
    )


def types(report: object) -> set[str]:
    return {i.type for i in report.issues}  # type: ignore[attr-defined]


def error_types(report: object) -> set[str]:
    return {i.type for i in report.errors}  # type: ignore[attr-defined]


# §16.1 — código válido
def test_valid_code_is_not_executed_but_has_no_errors() -> None:
    report = validate(answer(), REQUEST)
    assert report.errors == []
    assert report.status == ValidationStatus.NOT_EXECUTED  # sin sandbox no hay VERIFIED
    assert report.test_cases == 9
    assert all(report.checks.values())
    statuses = {r.description: r.status for r in report.requirements}
    assert statuses["Existe la función validar_email"] == RequirementStatus.PASS
    assert statuses["Tests con pytest"] == RequirementStatus.PASS
    assert statuses["Al menos 8 casos de test"] == RequirementStatus.PASS
    assert statuses["No usa librerías externas"] == RequirementStatus.PASS
    assert statuses["Explica cómo ejecutar"] == RequirementStatus.PASS
    # Comportamiento: nunca PASS sin ejecución.
    assert statuses["Devuelve un booleano"] == RequirementStatus.PARTIAL
    assert statuses["Gestiona tipos de entrada incorrectos"] == RequirementStatus.PARTIAL


# §16.2 — SyntaxError
@pytest.mark.parametrize(
    ("code", "kind"),
    [
        ("def f(:\n    return 1\n", "syntax_error"),
        ("def f():\nreturn 1\n", "indentation_error"),
        ("return 1\n", "syntax_error"),  # lo acepta ast.parse; no el compilador
        ("x = (1,\n", "syntax_error"),  # código incompleto
    ],
)
def test_syntax_errors_are_detected_with_line(code: str, kind: str) -> None:
    report = validate(f"```python\n{code}```")
    issue = next(i for i in report.issues if i.type == kind)
    assert issue.line is not None
    assert report.status == ValidationStatus.FAILED
    assert report.checks["Sintaxis Python correcta"] is False


# §16.3 — import faltante, dependencia no disponible, import sin usar
def test_missing_import_is_reported_like_a_name_error() -> None:
    report = validate(answer(implementation=IMPLEMENTATION.replace("import re\n", "")), REQUEST)
    issue = next(i for i in report.issues if i.type == "missing_import")
    assert "«re»" in issue.message and issue.file == "email_validator.py"
    assert report.status == ValidationStatus.FAILED


def test_third_party_dependency_not_in_sandbox_is_reported() -> None:
    report = validate("```python\nimport requests\n\nrequests.get('x')\n```")
    assert "missing_dependency" in error_types(report)


def test_local_modules_and_pytest_are_importable() -> None:
    report = validate(answer(), REQUEST)
    assert not types(report) & {"missing_dependency", "missing_import", "undefined_name"}


def test_unused_import_is_a_warning() -> None:
    report = validate("```python\nimport os\n\n\ndef f() -> int:\n    return 1\n```")
    issue = next(i for i in report.issues if i.type == "unused_import")
    assert issue.severity == "warning"
    assert report.status == ValidationStatus.NOT_EXECUTED


def test_undefined_name_is_an_error() -> None:
    report = validate("```python\ndef f() -> int:\n    return total + 1\n```")
    assert "undefined_name" in error_types(report)


def test_names_defined_in_any_scope_are_not_false_positives() -> None:
    code = (
        "import json\n\n\ndef f(items):\n"
        "    out = [x for x in items if (y := x)]\n"
        "    try:\n        return json.dumps(out)\n    except ValueError as exc:\n"
        "        raise RuntimeError(str(exc)) from exc\n"
    )
    report = validate(f"```python\n{code}```")
    assert report.errors == []


# §16.4 — regex inválida
def test_invalid_regex_is_detected() -> None:
    code = 'import re\n\n\ndef f(s: str) -> bool:\n    return re.match(r"[a-z", s) is not None\n'
    report = validate(f"```python\n{code}```")
    issue = next(i for i in report.issues if i.type == "regex_error")
    assert issue.line == 5
    assert report.checks["Expresiones regulares compilan"] is False


def test_regex_flags_are_respected_when_compiling() -> None:
    # Con re.VERBOSE el espacio y el comentario son válidos; sin evaluar flags daría otro patrón.
    code = (
        'import re\n\nP = re.compile(r"a  # letra a", re.VERBOSE | re.IGNORECASE)\nP.match("a")\n'
    )
    assert "regex_error" not in types(validate(f"```python\n{code}```"))


def test_permissive_and_redos_regexes_are_warnings() -> None:
    code = (
        'import re\n\nA = re.compile(r".*")\nB = re.compile(r"(a+)+$")\n'
        'C = re.compile(r"(\\.[a-z]+)*x")\n'
    )
    report = validate(f"```python\n{code}```")
    assert {"regex_too_permissive", "regex_redos_risk"} <= types(report)
    redos = [i for i in report.issues if i.type == "regex_redos_risk"]
    assert len(redos) == 1 and redos[0].line == 4  # el literal «\.» no es ambiguo
    assert report.errors == []


def test_regex_from_import_alias_is_checked() -> None:
    code = 'from re import compile as c\n\nP = c(r"(")\n'
    assert "regex_error" in types(validate(f"```python\n{code}```"))


# §16.5 — tests pytest válidos (ver test_valid_code...) y conteo de parametrize
def test_parametrize_combinations_are_multiplied() -> None:
    tests = (
        "import pytest\n\n\n@pytest.mark.parametrize('a', [1, 2])\n"
        "@pytest.mark.parametrize('b', [3, 4, 5])\ndef test_x(a, b):\n    assert a < b\n"
    )
    report = validate(f"**test_x.py**\n```python\n{tests}```")
    assert report.test_cases == 6


def test_non_literal_parametrize_makes_the_count_partial() -> None:
    tests = (
        "import pytest\n\nCASOS = [1, 2]\n\n\n"
        "@pytest.mark.parametrize('a', CASOS)\ndef test_x(a):\n    assert a\n"
    )
    report = validate(f"**test_x.py**\n```python\n{tests}```", "tests con pytest, al menos 8 casos")
    count = next(r for r in report.requirements if r.description.startswith("Al menos"))
    assert count.status == RequirementStatus.PARTIAL


# §16.6 — framework incorrecto o mezclado
def test_unittest_when_pytest_was_requested() -> None:
    tests = (
        "import unittest\n\nfrom email_validator import validar_email\n\n\n"
        "class TestEmail(unittest.TestCase):\n    def test_ok(self):\n"
        "        self.assertTrue(validar_email('a@b.com'))\n"
    )
    report = validate(answer(tests=tests), REQUEST)
    assert any("Se pidió pytest y se generó unittest" in i.message for i in report.issues)
    pytest_req = next(r for r in report.requirements if r.description == "Tests con pytest")
    assert pytest_req.status == RequirementStatus.FAIL


def test_parametrize_inside_testcase_is_a_mismatch() -> None:
    tests = (
        "import unittest\n\nimport pytest\n\nfrom email_validator import validar_email\n\n\n"
        "class TestEmail(unittest.TestCase):\n    @pytest.mark.parametrize('e', ['a@b.com'])\n"
        "    def test_email(self, e):\n        self.assertTrue(validar_email(e))\n"
    )
    report = validate(answer(tests=tests), REQUEST)
    mismatches = [i for i in report.issues if i.type == "test_framework_mismatch"]
    assert any("parametrize" in i.message for i in mismatches)
    assert any("mezclan" in i.message for i in mismatches)


def test_unittest_mock_with_pytest_is_not_a_mismatch() -> None:
    tests = TESTS.replace("import pytest\n", "from unittest.mock import patch\n\nimport pytest\n")
    tests += (
        "\n\ndef test_patch():\n    with patch('os.getcwd', return_value='x'):\n"
        "        assert True\n"
    )
    report = validate(answer(tests=tests), REQUEST)
    assert "test_framework_mismatch" not in types(report)


def test_tests_that_import_missing_names_do_not_match_the_implementation() -> None:
    tests = TESTS.replace("import validar_email", "import validar_email, normalizar")
    report = validate(answer(tests=tests), REQUEST)
    assert "test_implementation_mismatch" in error_types(report)


def test_test_without_assertions_is_flagged() -> None:
    tests = "from email_validator import validar_email\n\n\ndef test_x():\n    validar_email('a')\n"
    report = validate(answer(tests=tests))
    assert "test_without_assertions" in types(report)


# §16.7 — tests insuficientes
def test_not_enough_test_cases() -> None:
    tests = (
        "import pytest\n\nfrom email_validator import validar_email\n\n\n"
        "def test_uno():\n    assert validar_email('a@b.com')\n"
    )
    report = validate(answer(tests=tests), REQUEST)
    count = next(r for r in report.requirements if r.description == "Al menos 8 casos de test")
    assert count.status == RequirementStatus.FAIL
    assert count.evidence == "1 casos"
    assert report.status == ValidationStatus.FAILED


# §16.14 — código truncado
def test_truncated_by_length_limit() -> None:
    report = validate(answer(), REQUEST, truncated=True)
    assert "truncated_output" in error_types(report)
    assert report.status == ValidationStatus.FAILED


def test_unclosed_code_block() -> None:
    text = answer() + "\n**extra.py**\n```python\ndef f():\n    return 1"
    report = validate(text, REQUEST)
    assert "unclosed_code_block" in error_types(report)


@pytest.mark.parametrize(
    "ending",
    ["Y así continúa...", "El resto del código es igual.", "Añade aquí tus casos…"],
)
def test_answers_that_end_unfinished(ending: str) -> None:
    report = validate(answer(tail=ending), REQUEST)
    assert "incomplete_ending" in error_types(report)


# §16.15 — archivo solicitado ausente
def test_requested_file_missing() -> None:
    text = f"**email_validator.py**\n```python\n{IMPLEMENTATION}```\n"
    report = validate(text, "Genera email_validator.py y test_email_validator.py")
    issue = next(i for i in report.issues if i.type == "missing_file")
    assert issue.file == "test_email_validator.py"
    file_req = next(r for r in report.requirements if "test_email_validator.py" in r.description)
    assert file_req.status == RequirementStatus.FAIL


# §16.18 — el modelo afirma falsamente que los tests pasan
def test_claim_without_execution_is_never_repeated_as_fact() -> None:
    report = validate(answer(tail="He ejecutado el código y todos los tests pasan."), REQUEST)
    claims = [i for i in report.issues if i.type == "unverified_claim"]
    assert claims and all(i.severity == "warning" for i in claims)
    text = render(report)
    assert "NOT EXECUTED" in text
    assert "superados" not in text  # el informe no dice que algo pasó
    assert "No se puede garantizar que funcione." in text


def test_claim_contradicted_by_a_failed_execution_is_an_error() -> None:
    failed = ExecutionResult(exit_code=1, tests_passed=7, tests_failed=2)
    report = validate(answer(tail="Todos los tests pasan."), REQUEST, execution=failed)
    assert {"false_claim", "test_failure"} <= error_types(report)
    assert report.status == ValidationStatus.FAILED


# §16.19 — placeholders
@pytest.mark.parametrize(
    "body",
    [
        "    ...\n",
        "    pass\n",
        '    """Valida."""\n    ...\n',
        "    # resto del código\n    return True\n",
        "    # TODO: implementar\n    return True\n",
    ],
)
def test_placeholders_are_errors(body: str) -> None:
    report = validate(f"```python\ndef validar(x: str) -> bool:\n{body}```")
    assert error_types(report) & {"placeholder", "omission_marker"}
    assert report.checks["Respuesta completa"] is False


def test_abstract_and_protocol_bodies_are_not_placeholders() -> None:
    code = (
        "from abc import ABC, abstractmethod\nfrom typing import Protocol\n\n\n"
        "class Base(ABC):\n    @abstractmethod\n    def run(self) -> None: ...\n\n\n"
        "class Runner(Protocol):\n    def run(self) -> None: ...\n"
    )
    assert "placeholder" not in types(validate(f"```python\n{code}```"))


# Estado y requisitos con una ejecución real (contrato para la Fase 3)
def test_verified_only_with_a_successful_execution_and_all_requirements() -> None:
    ok = ExecutionResult(exit_code=0, tests_passed=9)
    request = "Crea una función validar_email que devuelva un booleano, con tests pytest"
    report = validate(answer(), request, execution=ok)
    assert report.status == ValidationStatus.VERIFIED
    assert "9 tests ejecutados en sandbox: 9 superados, 0 fallidos" in render(report)


def test_partially_verified_when_a_requirement_cannot_be_proven() -> None:
    ok = ExecutionResult(exit_code=0, tests_passed=9)
    report = validate(answer(), "Función validar_email. Gestiona tipos incorrectos", execution=ok)
    # Hay isinstance y tests superados: PASS. Un requisito sin evidencia lo dejaría parcial.
    assert report.status == ValidationStatus.VERIFIED
    no_types = IMPLEMENTATION.replace(
        "    if not isinstance(email, str):\n        return False\n", ""
    )
    partial = validate(
        answer(implementation=no_types),
        "Función validar_email. Gestiona tipos incorrectos",
        execution=ok,
    )
    assert partial.status == ValidationStatus.PARTIALLY_VERIFIED


def test_execution_without_tests_is_not_success() -> None:
    assert ExecutionResult(exit_code=0, tests_passed=0).succeeded is False
    assert ExecutionResult(exit_code=0, tests_passed=3, timed_out=True).succeeded is False


# Parser
def test_parser_reads_names_from_comment_and_structured_json() -> None:
    parsed = parse_answer("```python\n# archivo: app/main.py\nx = 1\n```")
    assert [f.path for f in parsed.files] == ["app/main.py"]
    structured = parse_answer('{"files": [{"path": "a.py", "content": "x = 1\\n"}]}')
    assert structured.structured and structured.files[0].language == "python"


def test_parser_keeps_the_last_version_of_a_repeated_file_and_skips_output_blocks() -> None:
    text = (
        "**a.py**\n```python\nx = 1\n```\nSalida:\n```\n1\n```\n"
        "Corregido, **a.py**:\n```python\nx = 2\n```\n"
    )
    files = parse_answer(text).files
    assert [(f.path, f.content) for f in files] == [("a.py", "x = 2\n")]


def test_requirements_ignore_words_that_are_not_identifiers() -> None:
    report = validate(answer(), "Escribe una función recursiva y una clase base")
    assert report.requirements == []


def test_no_code_is_a_failure() -> None:
    report = validate("Claro, aquí tienes la explicación sin código.")
    assert "no_code" in error_types(report)
