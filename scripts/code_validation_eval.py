#!/usr/bin/env python3
"""Mide el Code Validation Engine con el modelo REAL, por el mismo camino que el producto
(ADR-0041, Fase 8). Solo biblioteca estándar: se lanza en el anfitrión contra NEXARO en marcha.

Por cada caso de `scripts/eval/code_cases.json`:
  1. /api/chat (agente Desarrollador, modelo «router» o --model) genera el código y sus tests.
  2. /api/code/validate valida, ejecuta en el sandbox y autocorrige con el mismo modelo.
  3. Tests OCULTOS del caso (el modelo no los ve) sobre el código del primer intento y sobre el
     entregado, en un contenedor desechable (sandbox de scripts/quality_eval.py).

Por qué los tests ocultos: VERIFIED significa que pasan los tests QUE ESCRIBIÓ EL MODELO, que
pueden ser flojos o estar mal. Los ocultos dicen si el código es correcto de verdad y si la
autocorrección lo mejora o solo arregla sus propios tests.

Uso (PowerShell, con NEXARO + compose.sandbox.yaml en marcha y la imagen del sandbox construida):
  $env:NEXARO_EVAL_EMAIL = "tu@correo"; $env:NEXARO_EVAL_PASSWORD = "..."
  python scripts/code_validation_eval.py --url http://127.0.0.1:8002 --report eval-out/codigo.md
Opciones: --model qwen2.5-coder:3b (por defecto «router»), --cases email,fizzbuzz, --no-hidden,
--keep (no borra las conversaciones creadas).

Código de salida: 0 si se evaluó al menos un caso (el informe dice cuántos fallaron); 1 si no se
pudo evaluar ninguno (login, NEXARO caído...).
"""

import argparse
import contextlib
import getpass
import http.cookiejar
import json
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "scripts" / "eval" / "code_cases.json"
sys.path.insert(0, str(ROOT / "scripts"))
import quality_eval  # noqa: E402 - sandbox Docker de los tests ocultos (mismos límites)

# Imagen de los tests ocultos: la del sandbox de NEXARO (ya construida para compose.sandbox.yaml).
# Se fija en el módulo, sin tocar os.environ: importar este script no cambia nada fuera de él.
quality_eval.SANDBOX_IMAGE = os.environ.get("EVAL_SANDBOX_IMAGE", "nexaro-sandbox-python:1")

POLL_SECONDS = 2.0
_FENCE = re.compile(r"```([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.DOTALL)


@dataclass
class CaseResult:
    case_id: str
    error: str | None = None
    model: str | None = None
    correction_model: str | None = None
    first_status: str | None = None
    final_status: str | None = None
    attempts: int = 0
    stop_reason: str | None = None
    first_errors: list[str] = field(default_factory=list)
    final_errors: list[str] = field(default_factory=list)
    tests_passed: int | None = None
    tests_failed: int | None = None
    hidden_first: bool | None = None  # None: no ejecutado
    hidden_final: bool | None = None
    hidden_detail: str = ""
    chat_seconds: float | None = None
    validation_seconds: float | None = None


class Nexaro:
    def __init__(self, url: str, timeout: float) -> None:
        self.url = url.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 - URL de NEXARO indicada por el usuario
            self.url + path, data=data, method=method,
            headers={"Content-Type": "application/json", "Origin": self.url},
        )  # fmt: skip
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"{method} {path} → {exc.code}: {detail}") from None
        return json.loads(raw) if raw else None


def implementation(files: list[tuple[str, str]], module: str) -> str:
    """Código del módulo pedido (sin los tests). Si no viene con su nombre, el primer archivo
    Python que no sea de tests."""
    named = [content for path, content in files if Path(path).stem == module]
    if named:
        return named[-1]
    code = [c for p, c in files if not Path(p).name.startswith("test_") and p.endswith(".py")]
    return code[0] if code else ""


def answer_files(answer: str) -> list[tuple[str, str]]:
    """Archivos de la primera respuesta, con el nombre de la línea anterior o de un comentario
    inicial (misma idea que code_validation.parser, sin importarlo: el script va en el host)."""
    files: list[tuple[str, str]] = []
    position = 0
    for match in _FENCE.finditer(answer):
        lang, code = match.group(1).lower(), match.group(2)
        before = answer[position : match.start()].strip().splitlines()
        position = match.end()
        if lang in {"bash", "sh", "shell", "powershell", "console"}:
            continue
        names = re.findall(r"[\w./-]+\.py", (before[-1] if before else "") + "\n" + code[:120])
        files.append((names[0] if names else f"snippet_{len(files) + 1}.py", code))
    return files


def hidden_check(code: str, tests: str) -> tuple[bool | None, str]:
    if not code.strip():
        return False, "sin código del módulo"
    check = quality_eval.run_python(code, tests)
    if check.detail.startswith("no ejecutado"):
        return None, check.detail
    return check.passed, check.detail


def evaluate(
    nexaro: Nexaro, case: dict[str, Any], model: str, hidden: bool, keep: bool
) -> CaseResult:
    result = CaseResult(case["id"])
    started = time.monotonic()
    message = {"message": case["prompt"], "agent": "developer", "model": model}
    chat = nexaro.call("POST", "/api/chat", message)
    result.chat_seconds = round(time.monotonic() - started, 1)
    answer = chat["answer"]
    used = (chat.get("routing") or {}).get("model") or (None if model == "router" else model)
    result.model = used
    try:
        job = nexaro.call("POST", "/api/code/validate", {
            "answer": answer, "request": case["prompt"], "conversation_id": chat["conversation_id"],
            "agent": "developer", "model": used or "router",
        })  # fmt: skip
        started = time.monotonic()
        while True:
            data = nexaro.call("GET", f"/api/code/validation/{job['id']}")
            if data["done"]:
                break
            time.sleep(POLL_SECONDS)
        result.validation_seconds = round(time.monotonic() - started, 1)
        if data["status"] == "error":
            result.error = data.get("error") or "error"
            return result
        history = data["history"]
        result.first_status = history[0]["status"] if history else None
        result.final_status = data["status"]
        result.attempts = data["attempts"]
        result.stop_reason = data["stop_reason"]
        result.correction_model = data["models"]["correction"]
        result.first_errors = [e["type"] for e in history[0]["errors"]] if history else []
        report = data["report"] or {}
        result.final_errors = [i["type"] for i in report.get("issues", [])
                               if i["severity"] == "error"]  # fmt: skip
        execution = report.get("execution") or {}
        result.tests_passed = execution.get("tests_passed")
        result.tests_failed = execution.get("tests_failed")
        if hidden:
            first_code = implementation(answer_files(answer), case["module"])
            final_code = implementation([(f["path"], f["content"]) for f in data["files"]],
                                        case["module"])  # fmt: skip
            result.hidden_first, first_detail = hidden_check(first_code, case["hidden_tests"])
            result.hidden_final, final_detail = hidden_check(final_code, case["hidden_tests"])
            result.hidden_detail = "" if result.hidden_final else final_detail or first_detail
    finally:
        if not keep:  # un fallo al borrar no impide el informe
            with contextlib.suppress(RuntimeError):
                nexaro.call("DELETE", f"/api/conversations/{chat['conversation_id']}")
    return result


def _pct(part: int, total: int) -> str:
    return f"{part}/{total} ({round(100 * part / total)} %)" if total else "0/0"


def _median(values: list[float | None]) -> str:
    present = [v for v in values if v is not None]
    return f"{statistics.median(present):.1f} s" if present else "—"


def _mark(value: bool | None) -> str:
    return "—" if value is None else ("✓" if value else "✗")


def render_report(results: list[CaseResult], model: str) -> str:
    done = [r for r in results if r.error is None]
    failed_first = [r for r in done if r.first_status == "FAILED"]
    corrected = [r for r in failed_first if r.final_status != "FAILED"]
    hidden = [r for r in done if r.hidden_final is not None and r.hidden_first is not None]

    def count(condition: Any) -> int:
        return sum(1 for r in done if condition(r))

    verified_first = count(lambda r: r.first_status == "VERIFIED")
    verified_final = count(lambda r: r.final_status == "VERIFIED")
    hidden_first = sum(bool(r.hidden_first) for r in hidden)
    hidden_final = sum(bool(r.hidden_final) for r in hidden)
    false_verified = count(lambda r: r.final_status == "VERIFIED" and r.hidden_final is False)
    budget_stops = count(lambda r: r.stop_reason == "context_budget")
    header = (
        "| Caso | Modelo (gen. / corr.) | 1.er intento | Final | Intentos | Parada "
        "| Tests propios | Ocultos 1.º → final | Chat | Validación |"
    )
    lines = [
        "# Evaluación del Code Validation Engine",
        "",
        f"Modelo pedido: `{model}` · casos: {len(results)} · evaluados: {len(done)}",
        "",
        "## Resumen",
        "",
        "| Métrica | Valor |",
        "|---|---|",
        f"| VERIFIED en el 1.er intento | {_pct(verified_first, len(done))} |",
        f"| VERIFIED al final | {_pct(verified_final, len(done))} |",
        f"| Fallaban y la autocorrección los arregló | {_pct(len(corrected), len(failed_first))} |",
        f"| Tests ocultos superados: 1.er intento → final | "
        f"{_pct(hidden_first, len(hidden))} → {_pct(hidden_final, len(hidden))} |",
        f"| VERIFIED pero suspenden los tests ocultos | {false_verified} |",
        f"| Parados por presupuesto de contexto | {budget_stops} |",
        f"| Mediana: generación en el chat | {_median([r.chat_seconds for r in done])} |",
        f"| Mediana: validación + correcciones | {_median([r.validation_seconds for r in done])} |",
        "",
        "## Por caso",
        "",
        header,
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        if r.error:
            lines.append(f"| {r.case_id} | {r.model or '—'} | error: {r.error} | | | | | | | |")
            continue
        own = "—" if r.tests_passed is None else f"{r.tests_passed} ✓ / {r.tests_failed} ✗"
        lines.append(
            f"| {r.case_id} | {r.model or '—'} / {r.correction_model or '—'} | {r.first_status} "
            f"({', '.join(r.first_errors) or 'sin errores'}) | {r.final_status} | {r.attempts} | "
            f"{r.stop_reason} | {own} | {_mark(r.hidden_first)} → {_mark(r.hidden_final)} | "
            f"{r.chat_seconds} s | {r.validation_seconds} s |"
        )
    problems = [r for r in done if r.final_errors or r.hidden_detail]
    if problems:
        lines += ["", "## Detalle de lo que no quedó bien", ""]
        for r in problems:
            if r.final_errors:
                lines.append(
                    f"- **{r.case_id}**: errores finales {', '.join(sorted(set(r.final_errors)))}"
                )
            if r.hidden_detail:
                lines.append(f"- **{r.case_id}**: tests ocultos → {r.hidden_detail}")
    lines += [
        "",
        "VERIFIED = pasan los tests que escribió el modelo en el sandbox. Los tests ocultos los "
        "define el caso y el modelo no los ve.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--model", default="router")
    parser.add_argument("--cases", default="", help="ids separados por comas (por defecto, todos)")
    parser.add_argument("--cases-file", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--timeout", type=float, default=900.0, help="segundos por petición HTTP")
    parser.add_argument("--no-hidden", action="store_true", help="sin tests ocultos (sin Docker)")
    parser.add_argument("--keep", action="store_true", help="no borrar las conversaciones creadas")
    args = parser.parse_args(argv)

    cases = json.loads(args.cases_file.read_text(encoding="utf-8"))
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    hidden = not args.no_hidden
    if hidden and (problem := quality_eval.sandbox_problem()):
        print(f"Tests ocultos desactivados: {problem}", file=sys.stderr)
        hidden = False

    email = os.environ.get("NEXARO_EVAL_EMAIL") or input("Email de NEXARO: ")
    password = os.environ.get("NEXARO_EVAL_PASSWORD") or getpass.getpass("Contraseña: ")
    nexaro = Nexaro(args.url, args.timeout)
    try:
        nexaro.call("POST", "/api/auth/login", {"email": email, "password": password})
    except (RuntimeError, OSError) as exc:
        print(f"No se pudo iniciar sesión en {args.url}: {exc}", file=sys.stderr)
        return 1

    results: list[CaseResult] = []
    for number, case in enumerate(cases, start=1):
        print(f"[{number}/{len(cases)}] {case['id']}...", end=" ", flush=True)
        try:
            result = evaluate(nexaro, case, args.model, hidden, args.keep)
        except (RuntimeError, OSError, KeyError) as exc:
            result = CaseResult(case["id"], error=str(exc)[:200])
        results.append(result)
        print(result.error or f"{result.first_status} → {result.final_status} "
              f"({result.attempts} intentos, ocultos {_mark(result.hidden_final)})")  # fmt: skip

    report = render_report(results, args.model)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
        print(f"Informe: {args.report}")
    else:
        print(report)
    return 0 if any(r.error is None for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
