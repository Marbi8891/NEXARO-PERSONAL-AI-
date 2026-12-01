"""scripts/code_validation_eval.py: casos justos, extracción del código, informe y el recorrido
completo contra un NEXARO falso (sin modelo ni Docker)."""

import importlib.util
import json
import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("code_eval", ROOT / "scripts/code_validation_eval.py")
assert SPEC and SPEC.loader
ce = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ce)

CASES = {c["id"]: c for c in json.loads(ce.DEFAULT_CASES.read_text(encoding="utf-8"))}

# Soluciones escritas a mano: si un test oculto no las aprueba, el test oculto es injusto (o el
# enunciado no lo pide) y la medición mentiría.
REFERENCE = {
    "email": """
import re
_P = re.compile(r"[^@\\s]+@[^@\\s]+\\.[A-Za-z]{2,}")
def validar_email(email):
    return isinstance(email, str) and email.count("@") == 1 and _P.fullmatch(email) is not None
""",
    "palindromo": """
import unicodedata
def es_palindromo(texto):
    if not isinstance(texto, str):
        raise TypeError("texto debe ser str")
    plano = unicodedata.normalize("NFD", texto.lower())
    letras = [c for c in plano if c.isalnum()]
    return letras == letras[::-1]
""",
    "fizzbuzz": """
def fizzbuzz(n):
    if n < 0:
        raise ValueError(n)
    return ["FizzBuzz" if i % 15 == 0 else "Fizz" if i % 3 == 0 else "Buzz" if i % 5 == 0
            else str(i) for i in range(1, n + 1)]
""",
    "duracion": """
import re
_P = re.compile(r"(?:(\\d+)h)?\\s*(?:(\\d{1,2})m)?")
def parse_duracion(texto):
    t = texto.strip().lower()
    m = _P.fullmatch(t)
    if not t or not m or (m.group(1) is None and m.group(2) is None):
        raise ValueError(texto)
    minutos = int(m.group(2) or 0)
    if minutos >= 60:
        raise ValueError(texto)
    return int(m.group(1) or 0) * 60 + minutos
""",
    "telefono": """
import re
def normalizar_telefono(texto):
    digitos = re.sub(r"[\\s.-]", "", texto)
    for prefijo in ("+34", "0034"):
        if digitos.startswith(prefijo):
            digitos = digitos[len(prefijo):]
            break
    return digitos if re.fullmatch(r"[6-9]\\d{8}", digitos) else None
""",
    "palabras": """
def contar_palabras(texto):
    for signo in '.,;:!?¿¡"\\'()':
        texto = texto.replace(signo, " ")
    cuenta = {}
    for palabra in texto.lower().split():
        cuenta[palabra] = cuenta.get(palabra, 0) + 1
    return cuenta
""",
}


def test_importing_the_script_does_not_change_the_environment() -> None:
    assert "EVAL_SANDBOX_IMAGE" not in os.environ or os.environ["EVAL_SANDBOX_IMAGE"] != (
        "nexaro-sandbox-python:1"
    )
    assert ce.quality_eval.SANDBOX_IMAGE.startswith("nexaro-sandbox-python")


def test_every_case_has_a_reference_solution_and_valid_fields() -> None:
    assert set(CASES) == set(REFERENCE)
    for case in CASES.values():
        assert {"id", "module", "prompt", "hidden_tests"} <= set(case)
        assert "pytest" in case["prompt"] and f"{case['module']}.py" in case["prompt"]


@pytest.mark.parametrize("case_id", sorted(REFERENCE))
def test_hidden_tests_are_fair(case_id: str) -> None:
    namespace: dict[str, Any] = {}
    exec(REFERENCE[case_id], namespace)  # noqa: S102 - código propio de referencia
    exec(CASES[case_id]["hidden_tests"], namespace)  # noqa: S102


@pytest.mark.parametrize("case_id", sorted(REFERENCE))
def test_hidden_tests_reject_a_wrong_solution(case_id: str) -> None:
    """Un test oculto que aprueba cualquier cosa no mide nada."""
    name = CASES[case_id]["hidden_tests"].split("(", 1)[0].split()[-1]
    namespace: dict[str, Any] = {name: lambda *a, **k: None}
    with pytest.raises(AssertionError):
        exec(CASES[case_id]["hidden_tests"], namespace)  # noqa: S102


def test_answer_files_reads_names_and_skips_commands() -> None:
    answer = (
        "**fizzbuzz.py**\n```python\ndef fizzbuzz(n): ...\n```\n"
        "Y los tests:\n```python\n# test_fizzbuzz.py\nimport pytest\n```\n"
        "```bash\npython -m pytest\n```"
    )
    files = ce.answer_files(answer)
    assert [path for path, _ in files] == ["fizzbuzz.py", "test_fizzbuzz.py"]
    assert ce.implementation(files, "fizzbuzz").startswith("def fizzbuzz")


def test_implementation_falls_back_to_the_first_non_test_file() -> None:
    files = [("test_x.py", "tests"), ("snippet_1.py", "codigo")]
    assert ce.implementation(files, "otro") == "codigo"
    assert ce.implementation([], "otro") == ""


class FakeNexaro(BaseHTTPRequestHandler):
    """Lo justo de la API: login, chat, validación (dos consultas hasta terminar) y borrado."""

    polls: ClassVar[int] = 0
    deleted: ClassVar[list[str]] = []
    bodies: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, status: int, body: Any = None) -> None:
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        if self.path == "/api/auth/login":
            self.send_header("Set-Cookie", "nexaro_session=s; Path=/")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeNexaro.bodies.append(body)
        if self.path == "/api/auth/login":
            self._send(200 if body["password"] == "ok" else 401, {"ok": True})
        elif self.path == "/api/chat":
            answer = f"**fizzbuzz.py**\n```python\n{REFERENCE['fizzbuzz']}```\n"
            self._send(200, {"conversation_id": "c1", "answer": answer,
                             "routing": {"model": "qwen2.5-coder:3b"}})  # fmt: skip
        elif self.path == "/api/code/validate":
            assert self.headers["Cookie"] == "nexaro_session=s"
            self._send(202, {"id": "j1", "status": "queued"})

    def do_GET(self) -> None:
        FakeNexaro.polls += 1
        done = FakeNexaro.polls >= 2
        self._send(200, {
            "done": done, "status": "VERIFIED" if done else "running", "attempts": 2,
            "stop_reason": "verified", "models": {"correction": "qwen2.5-coder:3b"},
            "history": [{"status": "FAILED", "errors": [{"type": "missing_import"}]}],
            "report": {"issues": [], "execution": {"tests_passed": 6, "tests_failed": 0}},
            "files": [{"path": "fizzbuzz.py", "content": REFERENCE["fizzbuzz"]}],
        })  # fmt: skip

    def do_DELETE(self) -> None:
        FakeNexaro.deleted.append(self.path)
        self._send(204)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    FakeNexaro.polls, FakeNexaro.deleted, FakeNexaro.bodies = 0, [], []
    monkeypatch.setattr(ce, "POLL_SECONDS", 0.01)
    httpd = HTTPServer(("127.0.0.1", 0), FakeNexaro)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def test_full_run_against_a_fake_nexaro(
    server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def fake_hidden(code: str, tests: str) -> tuple[bool, str]:
        calls.append(code)
        namespace: dict[str, Any] = {}
        exec(code, namespace)  # noqa: S102 - código de referencia, no del modelo
        exec(tests, namespace)  # noqa: S102
        return True, ""

    monkeypatch.setattr(ce, "hidden_check", fake_hidden)
    monkeypatch.setattr(ce.quality_eval, "sandbox_problem", lambda: None)
    monkeypatch.setenv("NEXARO_EVAL_EMAIL", "a@b.c")
    monkeypatch.setenv("NEXARO_EVAL_PASSWORD", "ok")
    report = tmp_path / "informe.md"
    code = ce.main(["--url", server, "--cases", "fizzbuzz", "--report", str(report)])
    assert code == 0
    text = report.read_text(encoding="utf-8")
    assert "| Fallaban y la autocorrección los arregló | 1/1 (100 %) |" in text
    assert (
        "| fizzbuzz | qwen2.5-coder:3b / qwen2.5-coder:3b | FAILED (missing_import) | VERIFIED"
        in text
    )
    assert "✓ → ✓" in text and len(calls) == 2  # ocultos: 1.er intento y final
    validate = next(b for b in FakeNexaro.bodies if "answer" in b)
    assert validate["model"] == "qwen2.5-coder:3b" and validate["conversation_id"] == "c1"
    assert FakeNexaro.deleted == ["/api/conversations/c1"]  # no deja conversaciones de prueba


def test_failed_login_exits_with_1(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXARO_EVAL_EMAIL", "a@b.c")
    monkeypatch.setenv("NEXARO_EVAL_PASSWORD", "mal")
    monkeypatch.setattr(ce.quality_eval, "sandbox_problem", lambda: None)
    assert ce.main(["--url", server, "--no-hidden"]) == 1


def test_report_counts_verified_that_fail_hidden_tests() -> None:
    results = [
        ce.CaseResult("a", first_status="VERIFIED", final_status="VERIFIED",
                      hidden_first=False, hidden_final=False, hidden_detail="AssertionError"),
        ce.CaseResult("b", error="timeout"),
    ]  # fmt: skip
    text = ce.render_report(results, "router")
    assert "| VERIFIED pero suspenden los tests ocultos | 1 |" in text
    assert "evaluados: 1" in text and "error: timeout" in text
