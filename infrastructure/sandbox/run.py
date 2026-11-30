"""Arranque del sandbox de código (ADR-0041). Se ejecuta DENTRO del contenedor efímero.

Lee los archivos de NEXARO_SANDBOX_PAYLOAD (base64 de JSON), los escribe en /tmp/work (tmpfs),
pasa Ruff y pytest con tiempo límite y escribe UNA línea final: el nonce seguido del resultado
en JSON. El runner solo acepta la última línea con su nonce.

Límite conocido: el código evaluado corre con el mismo usuario que este script y puede, si lo
intenta a propósito, alterar el resultado (p. ej. con un conftest.py). El sandbox protege al
anfitrión; no convierte en fiable un código hostil. El caso que se cubre es un modelo que se
equivoca, no uno que ataca su propia evaluación.
"""

import base64
import json
import os
import re
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET  # XML generado por pytest dentro del sandbox
from pathlib import Path

WORK = Path(os.environ.get("NEXARO_SANDBOX_WORKDIR", "/tmp/work"))  # noqa: S108
REPORT = WORK.parent / "junit.xml"
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]{1,121}$")
SAFE_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
ALLOWED_SUFFIXES = (".py", ".txt", ".json", ".toml", ".cfg", ".ini", ".md")
MAX_OUTPUT = 12_000
LINT_TIMEOUT = 15


def _safe(path: str) -> bool:
    return (
        bool(SAFE_PATH.match(path))
        and all(SAFE_PART.match(part) for part in path.split("/"))
        and path.endswith(ALLOWED_SUFFIXES)
    )


def _run(command: list[str], timeout: float) -> tuple[int | None, str, float]:
    """Proceso en su propio grupo: al vencer el plazo se mata el grupo entero (hijos incluidos).
    Código None = tiempo agotado."""
    started = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603 - argumentos fijos
        command,
        cwd=WORK,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        env={"HOME": "/tmp", "PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"},  # noqa: S108
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
        code: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        code = None
    text = out.decode("utf-8", errors="replace")
    return code, text[-MAX_OUTPUT:], round(time.monotonic() - started, 3)


def _lint() -> list[dict[str, object]]:
    code, out, _ = _run(
        ["ruff", "check", "--output-format", "json", "--no-cache", "--isolated",
         "--select", "E9,F,B", "--target-version", "py312", "."],
        LINT_TIMEOUT,
    )  # fmt: skip
    if code is None:
        return []
    try:
        found = json.loads(out)
    except ValueError:
        return []
    return [
        {
            "code": item.get("code"),
            "message": item.get("message"),
            "file": item.get("filename", "").removeprefix(str(WORK) + "/"),
            "line": (item.get("location") or {}).get("row"),
        }
        for item in found
    ]


def _junit() -> dict[str, int]:
    if not REPORT.is_file():
        return {}
    root = ET.parse(REPORT).getroot()  # noqa: S314 - lo acaba de escribir pytest aquí
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return {}
    counts = {k: int(suite.get(k, "0")) for k in ("tests", "failures", "errors", "skipped")}
    counts["passed"] = counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"]
    return counts


def main() -> int:
    nonce = os.environ.pop("NEXARO_SANDBOX_NONCE", "")
    payload = os.environ.pop("NEXARO_SANDBOX_PAYLOAD", "")
    timeout = float(os.environ.pop("NEXARO_SANDBOX_TIMEOUT", "30"))
    lint = os.environ.pop("NEXARO_SANDBOX_LINT", "0") == "1"
    result: dict[str, object] = {"phase": "setup"}
    try:
        files = json.loads(base64.b64decode(payload))
        if not isinstance(files, list) or not all(
            isinstance(f, dict)
            and isinstance(f.get("path"), str)
            and isinstance(f.get("content"), str)
            for f in files
        ):
            raise ValueError("formato de archivos no válido")
        WORK.mkdir(parents=True, exist_ok=True)
        for item in files:
            if not _safe(item["path"]):
                raise ValueError(f"ruta no permitida: {item['path'][:80]!r}")
            target = WORK / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item["content"], encoding="utf-8")
    except (ValueError, OSError) as exc:
        result.update(error=str(exc))
        print(nonce + json.dumps(result), flush=True)
        return 0

    if lint:
        result["lint"] = _lint()
    tests = [
        p for p in WORK.rglob("*.py") if p.name.startswith("test_") or p.name.endswith("_test.py")
    ]
    if tests:
        result["phase"] = "pytest"
        code, out, duration = _run(
            [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
             f"--junitxml={REPORT}", "-o", "junit_family=xunit2", "--rootdir", str(WORK), "."],
            timeout,
        )  # fmt: skip
        result.update(exit_code=code, output=out, duration=duration, **_junit())
    else:
        # Sin tests: se importa cada módulo (no se ejecuta su `if __name__ == "__main__"`), para
        # detectar al menos los errores al cargar. Esto nunca cuenta como tests superados.
        result["phase"] = "import"
        modules = [p.stem for p in WORK.glob("*.py")]
        script = "import importlib, sys\nfor m in sys.argv[1:]:\n    importlib.import_module(m)\n"
        code, out, duration = _run([sys.executable, "-B", "-c", script, *modules], timeout)
        result.update(exit_code=code, output=out, duration=duration)
    result["timed_out"] = code is None
    print(nonce + json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
