"""NEXARO Intelligence, fase 1 (ADR-0052): valoración de respuestas y calidad por modelo.

Una persona valora una respuesta del asistente de su propia conversación (útil / no útil y, si no
fue útil, un motivo de una lista cerrada). El agregado por modelo y agente es para el
administrador y nunca incluye contenido de mensajes ni quién valoró.

Lo que este módulo NO hace, a propósito: cambiar el enrutado. Con pocas valoraciones de una sola
persona, ajustar el NEXARO Router automáticamente sería aprender del ruido. El agregado marca
`enough_data` y la decisión de cambiar reglas sigue siendo humana (ADR-0052, «verified feedback»).
"""

import sqlite3
from typing import Any, Literal

Rating = Literal["up", "down"]

REASONS = ("incorrect", "incomplete", "ignored_instructions", "unsafe", "too_slow", "other")
# Por debajo de esto el porcentaje no se presenta como conclusión (varianza demasiado alta).
MIN_SAMPLE = 20
MAX_WINDOW_DAYS = 365

_TO_DB = {"up": 1, "down": -1}
_FROM_DB = {1: "up", -1: "down"}


class FeedbackError(Exception):
    pass


class FeedbackNotFoundError(FeedbackError):
    """El mensaje no existe, no es del asistente o es de una conversación ajena (misma
    respuesta en los tres casos: no se revela qué mensajes existen)."""


class FeedbackValidationError(FeedbackError, ValueError):
    pass


def as_api(rating: int | None, reason: str | None) -> dict[str, Any] | None:
    if rating is None:
        return None
    return {"rating": _FROM_DB[rating], "reason": reason}


def _owned_answer(db: sqlite3.Connection, user_id: str, message_id: int) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute(
        """
        SELECT m.id, m.model, m.agent FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        WHERE m.id = ? AND m.role = 'assistant' AND c.user_id = ?
        """,
        (message_id, user_id),
    ).fetchone()
    if row is None:
        raise FeedbackNotFoundError(message_id)
    return row


def set_feedback(
    db: sqlite3.Connection, user_id: str, message_id: int, rating: str, reason: str | None
) -> dict[str, Any]:
    """Crea o sustituye la valoración. Debe llamarse dentro de una transacción de escritura."""
    if rating not in _TO_DB:
        raise FeedbackValidationError("La valoración debe ser «up» o «down»")
    if reason is not None and reason not in REASONS:
        raise FeedbackValidationError("Motivo no válido")
    if rating == "up" and reason is not None:
        raise FeedbackValidationError("El motivo solo acompaña a una valoración negativa")
    answer = _owned_answer(db, user_id, message_id)
    db.execute(
        """
        INSERT INTO message_feedback (message_id, user_id, rating, reason, model, agent)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (message_id) DO UPDATE SET
            rating = excluded.rating,
            reason = excluded.reason,
            updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        """,
        (message_id, user_id, _TO_DB[rating], reason, answer["model"], answer["agent"]),
    )
    return {"message_id": message_id, "rating": rating, "reason": reason}


def clear_feedback(db: sqlite3.Connection, user_id: str, message_id: int) -> None:
    """Quita la valoración. Un mensaje ajeno da FeedbackNotFoundError; uno propio sin valorar,
    nada (idempotente)."""
    _owned_answer(db, user_id, message_id)
    db.execute(
        "DELETE FROM message_feedback WHERE message_id = ? AND user_id = ?",
        (message_id, user_id),
    )


def quality_report(db: sqlite3.Connection, days: int = 30) -> dict[str, Any]:
    """Agregado por modelo y agente en los últimos `days` días: una consulta para los totales y
    otra para los motivos (sin N+1). Solo números: ni contenido ni usuarios."""
    if not 1 <= days <= MAX_WINDOW_DAYS:
        raise FeedbackValidationError(f"La ventana debe estar entre 1 y {MAX_WINDOW_DAYS} días")
    since = f"-{days} days"
    groups = db.execute(
        """
        SELECT COALESCE(model, '') AS model, COALESCE(agent, '') AS agent,
               SUM(rating = 1) AS up, SUM(rating = -1) AS down
        FROM message_feedback
        WHERE updated_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
        GROUP BY 1, 2
        ORDER BY (SUM(rating = 1) + SUM(rating = -1)) DESC, 1, 2
        """,
        (since,),
    ).fetchall()
    reasons = db.execute(
        """
        SELECT COALESCE(model, '') AS model, COALESCE(agent, '') AS agent, reason, COUNT(*) AS n
        FROM message_feedback
        WHERE rating = -1 AND reason IS NOT NULL
          AND updated_at >= strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)
        GROUP BY 1, 2, 3
        """,
        (since,),
    ).fetchall()
    by_group: dict[tuple[str, str], dict[str, int]] = {}
    for r in reasons:
        by_group.setdefault((r["model"], r["agent"]), {})[r["reason"]] = r["n"]

    items = []
    for g in groups:
        up, down = int(g["up"] or 0), int(g["down"] or 0)
        total = up + down
        items.append(
            {
                "model": g["model"] or None,
                "agent": g["agent"] or None,
                "up": up,
                "down": down,
                "total": total,
                "approval_rate": round(up / total, 3) if total else None,
                "enough_data": total >= MIN_SAMPLE,
                "reasons": by_group.get((g["model"], g["agent"]), {}),
            }
        )
    return {"days": days, "min_sample": MIN_SAMPLE, "groups": items}
