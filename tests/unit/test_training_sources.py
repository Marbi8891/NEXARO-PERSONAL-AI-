"""Catálogo de fuentes de NEXARO Training (ADR-TRAIN-001): estructura válida y ninguna fuente o
modelo base aprobado sin una licencia compatible con uso comercial verificada."""

import json
import re
from datetime import date
from pathlib import Path

import pytest

CATALOG = Path(__file__).resolve().parents[2] / "packages" / "nexaro_training" / "sources.json"

REQUIRED = {
    "id",
    "name",
    "kind",
    "url",
    "license",
    "commercial_use",
    "restrictions",
    "format",
    "volume",
    "quality",
    "areas",
    "intended_use",
    "consulted_on",
    "status",
}
KINDS = {"reference", "documentation", "platform", "dataset", "base_model"}
COMMERCIAL = {"yes", "yes_with_conditions", "no", "unknown"}
STATUS = {"approved", "quarantine", "rejected"}
USES = {"training", "rag", "eval", "base_model"}
ID = re.compile(r"^[a-z0-9][a-z0-9.\-]*$")


def _catalog() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def _entries() -> list[dict]:
    data = _catalog()
    return [*data["sources"], *data["base_models"]]


def test_catalog_has_sources_and_base_models() -> None:
    data = _catalog()
    assert data["version"] == 1
    assert data["sources"]
    assert data["base_models"]


@pytest.mark.parametrize("entry", _entries(), ids=lambda e: e.get("id", "?"))
def test_entry_structure(entry: dict) -> None:
    assert set(entry) == REQUIRED, f"campos distintos de los requeridos: {set(entry) ^ REQUIRED}"
    assert ID.match(entry["id"])
    assert entry["kind"] in KINDS
    assert entry["commercial_use"] in COMMERCIAL
    assert entry["status"] in STATUS
    assert entry["intended_use"] in USES
    assert entry["url"].startswith("https://")
    date.fromisoformat(entry["consulted_on"])
    for field in ("name", "license", "restrictions", "format", "volume", "quality"):
        assert entry[field].strip(), f"{entry['id']}: «{field}» vacío"
    assert set(entry["areas"]) <= set(_catalog()["areas"])


@pytest.mark.parametrize("entry", _entries(), ids=lambda e: e.get("id", "?"))
def test_license_gate(entry: dict) -> None:
    """Regla de ADR-TRAIN-001: solo se aprueba lo comercialmente compatible y verificado."""
    if entry["status"] == "approved":
        assert entry["commercial_use"] in {"yes", "yes_with_conditions"}, entry["id"]
        assert "UNKNOWN" not in entry["license"], entry["id"]
    if entry["commercial_use"] == "no":
        assert entry["status"] == "rejected", entry["id"]


def test_ids_are_unique() -> None:
    ids = [e["id"] for e in _entries()]
    assert len(ids) == len(set(ids))


def test_base_models_are_only_in_base_models() -> None:
    data = _catalog()
    assert all(e["kind"] == "base_model" for e in data["base_models"])
    assert all(e["kind"] != "base_model" for e in data["sources"])


def test_known_non_commercial_entries_stay_rejected() -> None:
    """Hechos verificados el 2026-12-15: si alguien los aprueba por error, falla."""
    status = {e["id"]: e["status"] for e in _entries()}
    for blocked in ("securecode", "cyberstrike", "qwen2.5-3b-instruct"):
        assert status[blocked] == "rejected"
