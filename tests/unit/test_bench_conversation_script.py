"""El benchmark de conversación es aislado y sus preguntas miden lo que dicen medir."""

import re
from itertools import pairwise
from pathlib import Path

from ai_gateway.router import classify_task
from nexaro_core.security.prompt_injection import inspect_prompt
from products.personal_ai.guard import restricted_topic

SCRIPT = Path(__file__).parents[2] / "scripts" / "bench_conversation_isolated.ps1"


def _text() -> str:
    return SCRIPT.read_text(encoding="utf-8-sig")


def _questions() -> list[str]:
    block = _text().split("$questions = @(", 1)[1].split("\n)", 1)[0]
    return [q.replace("''", "'") for q in re.findall(r"'((?:[^']|'')*)'", block)]


def test_script_is_utf8_with_bom_for_windows_powershell() -> None:
    assert SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf")


def test_only_creates_and_removes_its_own_labelled_resources() -> None:
    body = _text().split("#>", 1)[1]
    create = body.index("'volume', 'create'")
    for guard in (
        "Test-ContainerExists $name",
        "Test-VolumeExists $volume",
        "Assert-PortFree $Port",
    ):
        assert body.index(guard) < create, guard
    assert "if ($volumeRun -ne $run)" in body
    assert "if ($LASTEXITCODE -eq 0 -and $containerRun -eq $run)" in body
    assert "if ($v -like 'nexaro-bench-*')" in body
    assert "nexaro-personal-ai_nexaro_data" not in body
    assert "nexaro-backend" not in body.replace("nexaro-personal-ai-backend", "")
    assert "127.0.0.1:${Port}:8000" in body
    assert re.search(r'"[^"]*\$(name|volume|run):', body) is None  # "$var:" rompe PowerShell


def test_reads_the_temporary_database_read_only() -> None:
    assert 'sqlite3.connect("file:/data/nexaro.db?mode=ro", uri=True)' in _text()


def test_questions_reach_the_model_and_alternate_tasks() -> None:
    questions = _questions()
    assert len(questions) == 16
    for question in questions:
        assert restricted_topic(question) is None, question
        assert inspect_prompt(question).decision == "allow", question
    tasks = [classify_task(q) for q in questions]
    # El router cambiaría de modelo entre turnos si no lo fija: código y no código alternan.
    switches = sum((a == "coding") != (b == "coding") for a, b in pairwise(tasks))
    assert switches >= 10


def test_comma_separated_images_work_with_pwsh_file() -> None:
    # `pwsh -File script.ps1 -Images a,b` entrega "a,b" como una sola cadena.
    body = _text().split("#>", 1)[1]
    split = body.index("$_ -split ','")
    assert split < body.index("foreach ($image in $Images)")
