"""Borradores de presupuesto (modo QUOTE): forma y comprobaciones deterministas, sin base."""

from typing import Any

import pytest

from products.factory import quote
from products.factory.service import FactoryValidationError


def req(kind: str, text: str) -> dict[str, Any]:
    return {"kind": kind, "text": text}


def task(phase: str, description: str, hours: float, covers: list[int] | None = None) -> dict:
    return {"phase": phase, "description": description, "hours": hours, "covers": covers or []}


GOOD_REQS = [req("funcional", "Reservar cita"), req("funcional", "Cancelar cita")]
GOOD_ITEMS = [
    task("Desarrollo", "Formulario de reserva", 8, [0]),
    task("Desarrollo", "Cancelación", 4, [1]),
    task("Pruebas", "Pruebas de reserva", 3, [0, 1]),
    task("Despliegue", "Puesta en producción", 2),
]


def codes(checks: list[dict[str, Any]]) -> list[str]:
    return [c["code"] for c in checks]


def test_a_complete_draft_only_reports_missing_history() -> None:
    reqs, items = quote.normalize(GOOD_REQS, GOOD_ITEMS)
    assert items[0]["hours_x100"] == 800 and items[2]["covers"] == [0, 1]
    assert codes(quote.run_checks(reqs, items, [])) == ["history_insufficient"]


@pytest.mark.parametrize(
    ("requirements", "work_items", "message"),
    [
        ([], [], "al menos una tarea"),
        (GOOD_REQS, [task("D", "x", 1, [2])], "no existe"),
        (GOOD_REQS, [task("D", "x", 0)], "horas"),
        ([req("otro", "x")], GOOD_ITEMS, "Tipo"),
        (GOOD_REQS, [task("", "x", 1)], "fase"),
    ],
)
def test_malformed_drafts_are_rejected(
    requirements: list[dict[str, Any]], work_items: list[dict[str, Any]], message: str
) -> None:
    with pytest.raises(FactoryValidationError, match=message):
        quote.normalize(requirements, work_items)


def test_missing_test_and_deploy_phases() -> None:
    reqs, items = quote.normalize([], [task("Desarrollo", "Todo", 10)])
    checks = quote.run_checks(reqs, items, [])
    assert [c["message"] for c in checks if c["code"] == "missing_phase"] == [
        "No hay ninguna tarea de pruebas",
        "No hay ninguna tarea de despliegue",
    ]


def test_phase_names_are_matched_without_accents_or_case() -> None:
    reqs, items = quote.normalize(
        [], [task("QA y VERIFICACIÓN", "x", 1), task("Publicación", "y", 1)]
    )
    assert "missing_phase" not in codes(quote.run_checks(reqs, items, []))


def test_uncovered_functional_requirements_are_named() -> None:
    reqs, items = quote.normalize(
        [*GOOD_REQS, req("funcional", "Pagar online"), req("no_funcional", "WCAG")], GOOD_ITEMS
    )
    check = next(c for c in quote.run_checks(reqs, items, []) if c["code"].startswith("uncov"))
    assert check["level"] == "warning" and check["refs"] == [2]


def test_without_any_coverage_it_is_only_informative() -> None:
    reqs, items = quote.normalize(GOOD_REQS, [{**t, "covers": []} for t in GOOD_ITEMS])
    checks = quote.run_checks(reqs, items, [])
    assert "coverage_unknown" in codes(checks) and "uncovered_requirement" not in codes(checks)


def test_large_duplicated_tasks_questions_and_assumptions() -> None:
    reqs, items = quote.normalize(
        [req("pregunta", "¿Pagos?"), req("supuesto", "Un local")],
        [
            *GOOD_ITEMS,
            task("Desarrollo", "Panel", 20),
            task("desarrollo", "  formulario  DE reserva", 2),
        ],
    )
    checks = {c["code"]: c for c in quote.run_checks(reqs, items, [])}
    assert checks["task_too_large"]["refs"] == [4]
    assert checks["duplicate_task"]["refs"] == [5]
    assert (checks["open_questions"]["level"], checks["open_questions"]["refs"]) == ("warning", [0])
    assert (checks["assumptions"]["level"], checks["assumptions"]["refs"]) == ("info", [1])


@pytest.mark.parametrize(
    ("history", "outlier"),
    [
        ([1000, 1700, 2000], False),  # 17 h frente a una mediana de 17 h
        ([400, 500, 500], True),  # más del triple de 5 h
        ([6000, 6000, 9000], True),  # menos de un tercio de 60 h
        ([500, 500], False),  # dos encargos no bastan
    ],
)
def test_history_comparison(history: list[int], outlier: bool) -> None:
    reqs, items = quote.normalize(GOOD_REQS, GOOD_ITEMS)  # 17 h
    found = codes(quote.run_checks(reqs, items, history))
    assert ("history_outlier" in found) is outlier
    assert ("history_insufficient" in found) is (len(history) < 3)


def test_engagement_digest_changes_with_content() -> None:
    base = {
        "requirements": [{"kind": "funcional", "text": "A", "origin": "usuario"}],
        "work_items": [{"phase": "D", "description": "x", "hours": 1.5, "origin": "ia"}],
    }
    changed = {**base, "work_items": [{**base["work_items"][0], "hours": 2}]}
    assert quote.engagement_digest(base) == quote.engagement_digest(dict(base))
    assert quote.engagement_digest(base) != quote.engagement_digest(changed)
