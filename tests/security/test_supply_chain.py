"""Cadena de suministro de la CI (ADR-0040): acciones fijadas por commit, permisos mínimos y
sin disparadores que den secretos a PR de terceros."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.security

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))


def test_every_action_is_pinned_to_a_full_commit_sha() -> None:
    """Una etiqueta (`@v4`) se puede mover a otro código; un SHA de 40 caracteres no."""
    assert WORKFLOWS
    unpinned = []
    for workflow in WORKFLOWS:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            match = re.search(r"uses:\s*([\w.-]+/[\w./-]+)@(\S+)", line)
            if match and not re.fullmatch(r"[0-9a-f]{40}", match.group(2)):
                unpinned.append(f"{workflow.name}: {match.group(1)}@{match.group(2)}")
    assert unpinned == []


def test_workflows_have_read_only_token_and_no_privileged_pr_triggers() -> None:
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        assert re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", text, re.MULTILINE)
        assert "pull_request_target" not in text  # daría secretos y escritura a un fork
        assert "write" not in re.findall(r"permissions:[^\n]*\n((?:\s+\w+:.*\n)+)", text)[0]


def test_dependency_updates_are_configured() -> None:
    config = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    for ecosystem in ("github-actions", "pip", "docker"):
        assert f"package-ecosystem: {ecosystem}" in config
