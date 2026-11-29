"""APEX, fase 1 (ADR-0032): planes deterministas, sin efectos."""

import pytest

from products.reasoning.planner import classify_task, plan_task


@pytest.mark.parametrize(
    ("task", "kind"),
    [
        ("Implementa una API y escribe pruebas", "coding"),
        ("Implement an API and write tests", "coding"),
        ("Audita y revisa la seguridad de mi repositorio", "analysis"),
        ("Investiga las últimas novedades y compara fuentes", "research"),
        ("Redacta una carta de presentación", "writing"),
        ("Organiza mi semana", "general"),
    ],
)
def test_classifies_spanish_and_english_tasks(task: str, kind: str) -> None:
    assert classify_task(task) == kind


def test_plan_has_numbered_steps_verification_and_safety_notes() -> None:
    plan = plan_task("  Arregla   el bug del login  ").to_dict()
    assert plan["task"] == "Arregla el bug del login"
    assert plan["task_type"] == "coding" and plan["complexity"] == "low"
    assert [s["id"] for s in plan["steps"]] == ["S1", "S2", "S3", "S4", "S5"]
    assert plan["verification"] and len(plan["safety_notes"]) == 3
    assert plan["plan_id"].startswith("apx_")


def test_complexity_grows_with_the_task() -> None:
    assert plan_task("palabra " * 20).complexity == "medium"
    assert plan_task("palabra " * 60).complexity == "high"
