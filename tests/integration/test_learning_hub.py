"""Learning Hub (ADR-0032): currículo, progreso personal y validación."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from tests.conftest import HEADERS

Factory = Callable[..., TestClient]
COURSE, LESSON = "python-fundamentos", "py-01"
PROGRESS = f"/api/learning/courses/{COURSE}/lessons/{LESSON}/progress"


def put(client: TestClient, url: str, **body: object):
    return client.put(url, json=body, headers=HEADERS)


def test_learning_requires_a_session(client: TestClient) -> None:
    assert client.get("/api/learning/courses").status_code == 401
    assert client.get("/api/learning/continue").status_code == 401
    assert put(client, PROGRESS, status="completed").status_code == 401


def test_curriculum_comes_from_code_in_order(logged_in: Factory) -> None:
    courses = logged_in("ana@example.com").get("/api/learning/courses").json()["courses"]
    course = next(c for c in courses if c["id"] == COURSE)
    assert [lesson["order"] for lesson in course["lessons"]] == [1, 2, 3, 4]
    assert course["lesson_count"] == 4 and course["completed_count"] == 0
    assert {lesson["status"] for lesson in course["lessons"]} == {"not_started"}


def test_progress_is_saved_and_counted(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    saved = put(ana, PROGRESS, status="completed", notes="mis notas")
    assert saved.status_code == 200
    first = saved.json()
    assert first["status"] == "completed" and first["notes"] == "mis notas"
    assert first["completed_at"] is not None
    lesson = ana.get(f"/api/learning/courses/{COURSE}/lessons/{LESSON}").json()
    assert lesson["progress"]["notes"] == "mis notas"
    assert "Variables" in lesson["title"] and lesson["exercise"]
    course = next(
        c for c in ana.get("/api/learning/courses").json()["courses"] if c["id"] == COURSE
    )
    assert course["completed_count"] == 1
    # Volver a completarla no cambia la fecha; dejarla en curso la borra.
    again = put(ana, PROGRESS, status="completed", notes="otra").json()
    assert again["completed_at"] == first["completed_at"]
    assert put(ana, PROGRESS, status="in_progress").json()["completed_at"] is None


def test_progress_payload_is_validated(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    assert put(ana, PROGRESS, status="hecho").status_code == 422
    assert put(ana, PROGRESS, status="in_progress", notes="x" * 3001).status_code == 422
    missing = f"/api/learning/courses/{COURSE}/lessons/no-existe/progress"
    assert put(ana, missing, status="completed").status_code == 404
    assert ana.get(f"/api/learning/courses/otro/lessons/{LESSON}").status_code == 404
    bad_origin = ana.put(
        PROGRESS, json={"status": "completed"}, headers={"Origin": "https://evil.example"}
    )
    assert bad_origin.status_code == 403


def test_continue_returns_the_latest_lesson_in_progress(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    assert ana.get("/api/learning/continue").json()["lesson"] is None
    put(ana, PROGRESS, status="in_progress")
    current = ana.get("/api/learning/continue").json()["lesson"]
    assert (current["course_id"], current["lesson_id"]) == (COURSE, LESSON)
    put(ana, PROGRESS, status="completed")
    assert ana.get("/api/learning/continue").json()["lesson"] is None


def test_planner_requires_a_session_and_returns_a_safe_plan(
    client: TestClient, logged_in: Factory
) -> None:
    body = {"task": "Revisa la seguridad de mi repositorio"}
    assert client.post("/api/reasoning/plan", json=body, headers=HEADERS).status_code == 401
    ana = logged_in("ana@example.com")
    plan = ana.post("/api/reasoning/plan", json=body, headers=HEADERS).json()
    assert plan["task_type"] == "analysis" and plan["autonomy"] == "read-only"
    assert plan["steps"] and plan["verification"]
    assert any("aprobación" in note for note in plan["safety_notes"])
    blank = ana.post("/api/reasoning/plan", json={"task": "   "}, headers=HEADERS)
    assert blank.status_code == 422
    status = ana.get("/api/reasoning/status").json()
    assert "ejecución de herramientas" in status["not_implemented"]
