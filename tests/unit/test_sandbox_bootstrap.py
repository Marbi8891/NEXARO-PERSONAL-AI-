"""infrastructure/sandbox/run.py: el script que corre DENTRO del contenedor del sandbox.

Aquí se ejecuta fuera de Docker con archivos de prueba escritos a mano (código de confianza):
se comprueba el protocolo (nonce + JSON), el conteo de pytest y el rechazo de rutas. El
aislamiento real se prueba con Docker en tests/security/test_sandbox_isolation.py."""

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

RUN = Path(__file__).resolve().parents[2] / "infrastructure" / "sandbox" / "run.py"
NONCE = "n0nce"
needs_ruff = pytest.mark.skipif(shutil.which("ruff") is None, reason="sin ruff")


def bootstrap(
    tmp_path: Path, files: list[dict[str, str]], timeout: int = 20, lint: bool = False
) -> dict[str, Any]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "NEXARO_SANDBOX_WORKDIR": str(tmp_path / "work"),
        "NEXARO_SANDBOX_NONCE": NONCE,
        "NEXARO_SANDBOX_TIMEOUT": str(timeout),
        "NEXARO_SANDBOX_LINT": "1" if lint else "0",
        "NEXARO_SANDBOX_PAYLOAD": base64.b64encode(json.dumps(files).encode()).decode(),
    }
    proc = subprocess.run(  # noqa: S603 - script del repositorio, archivos de prueba propios
        [sys.executable, "-B", str(RUN)], env=env, capture_output=True, text=True, timeout=120,
        check=True,
    )  # fmt: skip
    last = [ln for ln in proc.stdout.splitlines() if ln.startswith(NONCE)][-1]
    return json.loads(last[len(NONCE) :])  # type: ignore[no-any-return]


IMPL = "def doble(x):\n    return x * 2\n"
TESTS = (
    "import pytest\nfrom mod import doble\n\n\n@pytest.mark.parametrize('x,y', [(1, 2), (2, 4)])\n"
    "def test_ok(x, y):\n    assert doble(x) == y\n\n\ndef test_mal():\n    assert doble(3) == 7\n"
)


def test_counts_come_from_pytest_junit(tmp_path: Path) -> None:
    result = bootstrap(tmp_path, [{"path": "mod.py", "content": IMPL},
                                  {"path": "test_mod.py", "content": TESTS}])  # fmt: skip
    assert result["phase"] == "pytest"
    assert (result["tests"], result["passed"], result["failures"]) == (3, 2, 1)
    assert result["exit_code"] == 1 and result["timed_out"] is False
    assert "test_mal" in result["output"]


def test_without_tests_modules_are_imported_not_run_as_main(tmp_path: Path) -> None:
    code = "VALOR = 1\n\nif __name__ == '__main__':\n    raise SystemExit(3)\n"
    ok = bootstrap(tmp_path, [{"path": "app.py", "content": code}])
    assert ok["phase"] == "import" and ok["exit_code"] == 0
    broken = bootstrap(tmp_path / "b", [{"path": "app.py", "content": "import no_existe\n"}])
    assert broken["exit_code"] != 0 and "no_existe" in broken["output"]


def test_timeout_kills_the_whole_process_group(tmp_path: Path) -> None:
    loop = (
        "import subprocess, sys\n\ndef test_x():\n"
        "    subprocess.Popen([sys.executable, '-c', 'while True: pass'])\n"
        "    while True:\n        pass\n"
    )
    result = bootstrap(tmp_path, [{"path": "test_loop.py", "content": loop}], timeout=2)
    assert result["timed_out"] is True and result["exit_code"] is None


@pytest.mark.parametrize(
    "path", ["../fuera.py", "/etc/x.py", "a/../../b.py", ".env", "x.sh", "d/.oculto.py"]
)
def test_unsafe_paths_never_reach_the_disk(tmp_path: Path, path: str) -> None:
    result = bootstrap(tmp_path, [{"path": path, "content": "x = 1\n"}])
    assert "ruta no permitida" in result["error"]
    assert not (tmp_path / "fuera.py").exists()


def test_child_process_does_not_see_the_payload_or_nonce(tmp_path: Path) -> None:
    test = (
        "import os\n\n\ndef test_env():\n"
        "    assert not [k for k in os.environ if k.startswith('NEXARO_SANDBOX')]\n"
    )
    assert bootstrap(tmp_path, [{"path": "test_env.py", "content": test}])["passed"] == 1


@needs_ruff
def test_lint_reports_ruff_findings_with_relative_paths(tmp_path: Path) -> None:
    result = bootstrap(
        tmp_path, [{"path": "mod.py", "content": "def f():\n    return y\n"}], lint=True
    )
    codes = {(item["code"], item["file"], item["line"]) for item in result["lint"]}
    assert ("F821", "mod.py", 2) in codes
