"""Reglas de `products.personal_ai.feedback` y de la migración 26 (ADR-0057).

La base de datos repite las reglas del servicio (propiedad, solo respuestas, motivo solo con
valoración negativa, autor inmutable): un INSERT directo que se salte el servicio también falla.
"""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database, begin_write
from products.personal_ai import feedback as fb


@pytest.fixture
def seeded(client: TestClient, add_user: Callable[..., str], database: Database) -> dict[str, int]:
    """Dos usuarios; una conversación de `a` con un mensaje de usuario y dos respuestas."""
    a = add_user("a@example.com")
    add_user("b@example.com")
    with database.connect() as db:
        db.execute("INSERT INTO conversations (id, user_id) VALUES ('c1', ?)", (a,))
        ids = {}
        for key, role, model in (
            ("question", "user", None),
            ("answer", "assistant", "qwen2.5:3b"),
            ("answer2", "assistant", "llama3.2:3b"),
        ):
            cur = db.execute(
                "INSERT INTO messages (conversation_id, role, content, agent, model)"
                " VALUES ('c1', ?, 'x', 'general', ?)",
                (role, model),
            )
            ids[key] = int(cur.lastrowid or 0)
    return ids


def _user(database: Database, email: str) -> str:
    with database.connect() as db:
        return str(db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()["id"])


def test_set_snapshots_model_and_agent(database: Database, seeded: dict[str, int]) -> None:
    a = _user(database, "a@example.com")
    with database.connect() as db:
        begin_write(db)
        fb.set_feedback(db, a, seeded["answer"], "down", "too_slow")
        row = db.execute("SELECT * FROM message_feedback").fetchone()
    assert (row["rating"], row["reason"], row["model"], row["agent"]) == (
        -1,
        "too_slow",
        "qwen2.5:3b",
        "general",
    )


@pytest.mark.security
def test_service_refuses_foreign_and_non_assistant_messages(
    database: Database, seeded: dict[str, int]
) -> None:
    a, b = _user(database, "a@example.com"), _user(database, "b@example.com")
    with database.connect() as db:
        begin_write(db)
        with pytest.raises(fb.FeedbackNotFoundError):
            fb.set_feedback(db, b, seeded["answer"], "up", None)
        with pytest.raises(fb.FeedbackNotFoundError):
            fb.set_feedback(db, a, seeded["question"], "up", None)
        with pytest.raises(fb.FeedbackNotFoundError):
            fb.clear_feedback(db, b, seeded["answer"])
        with pytest.raises(fb.FeedbackValidationError):
            fb.set_feedback(db, a, seeded["answer"], "up", "incorrect")
        with pytest.raises(fb.FeedbackValidationError):
            fb.set_feedback(db, a, seeded["answer"], "sideways", None)


@pytest.mark.security
@pytest.mark.parametrize(
    ("who", "message", "rating", "reason"),
    [
        ("b@example.com", "answer", 1, None),  # conversación ajena
        ("a@example.com", "question", 1, None),  # mensaje de usuario
        ("a@example.com", "answer", 1, "incorrect"),  # motivo con valoración positiva
        ("a@example.com", "answer", 0, None),  # valor fuera de rango
        ("a@example.com", "answer", -1, "texto libre"),  # motivo fuera de la lista
    ],
)
def test_database_enforces_the_same_rules_without_the_service(
    database: Database,
    seeded: dict[str, int],
    who: str,
    message: str,
    rating: int,
    reason: str | None,
) -> None:
    user = _user(database, who)
    with database.connect() as db, pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO message_feedback (message_id, user_id, rating, reason)"
            " VALUES (?, ?, ?, ?)",
            (seeded[message], user, rating, reason),
        )


@pytest.mark.security
def test_author_and_message_are_immutable(database: Database, seeded: dict[str, int]) -> None:
    a, b = _user(database, "a@example.com"), _user(database, "b@example.com")
    with database.connect() as db:
        begin_write(db)
        fb.set_feedback(db, a, seeded["answer"], "up", None)
    with database.connect() as db:
        for statement, args in (
            ("UPDATE message_feedback SET user_id = ?", (b,)),
            ("UPDATE message_feedback SET message_id = ?", (seeded["answer2"],)),
        ):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(statement, args)


def test_deleting_the_message_cascades(database: Database, seeded: dict[str, int]) -> None:
    a = _user(database, "a@example.com")
    with database.connect() as db:
        begin_write(db)
        fb.set_feedback(db, a, seeded["answer"], "up", None)
    with database.connect() as db:
        db.execute("DELETE FROM messages WHERE id = ?", (seeded["answer"],))
        assert db.execute("SELECT COUNT(*) AS n FROM message_feedback").fetchone()["n"] == 0


def test_report_groups_by_model_counts_reasons_and_respects_the_window(
    database: Database, seeded: dict[str, int]
) -> None:
    a = _user(database, "a@example.com")
    with database.connect() as db:
        begin_write(db)
        fb.set_feedback(db, a, seeded["answer"], "down", "incorrect")
        fb.set_feedback(db, a, seeded["answer2"], "up", None)
    with database.connect() as db:
        report = fb.quality_report(db, 30)
        models = {g["model"]: g for g in report["groups"]}
        assert models["qwen2.5:3b"]["down"] == 1
        assert models["qwen2.5:3b"]["reasons"] == {"incorrect": 1}
        assert models["llama3.2:3b"]["approval_rate"] == 1.0
        # Fuera de la ventana: una valoración de hace 40 días no cuenta en 30.
        db.execute(
            "UPDATE message_feedback SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now',"
            " '-40 days') WHERE message_id = ?",
            (seeded["answer"],),
        )
        assert {g["model"] for g in fb.quality_report(db, 30)["groups"]} == {"llama3.2:3b"}
        assert len(fb.quality_report(db, 60)["groups"]) == 2
        with pytest.raises(fb.FeedbackValidationError):
            fb.quality_report(db, 0)


def test_enough_data_threshold() -> None:
    assert fb.MIN_SAMPLE >= 20  # por debajo, un porcentaje es ruido; no bajar sin ADR
