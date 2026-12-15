"""Borradores de presupuesto de la Fábrica (modo QUOTE, ADR-EAP-004).

Un borrador es una propuesta inmutable de requisitos y desglose con horas para un encargo. Lo crea
el agente de presupuestos (o el usuario) sin tocar el encargo; aplicarlo lo copia al encargo y es
una decisión humana. El dinero no forma parte del borrador: se calcula siempre con `budget()` y la
tarifa, los imprevistos y el IVA del encargo, así que un modelo nunca fija un importe.

Comprobaciones deterministas (`run_checks`), sin modelo:

- faltan las fases de Pruebas o de Despliegue;
- requisitos funcionales sin ninguna tarea que los cubra (si el desglose indica coberturas);
- tareas de más de 16 h (conviene dividirlas) y tareas repetidas;
- preguntas abiertas para el cliente y supuestos;
- total de horas muy lejos de los encargos anteriores del mismo usuario.

Los errores de forma (referencias inexistentes, horas fuera de rango, desglose vacío) impiden
crear el borrador; las comprobaciones son avisos que acompañan al borrador para quien decide.
"""

import hashlib
import json
import sqlite3
import statistics
import unicodedata
import uuid
from typing import Any

from products.factory.service import (
    KINDS,
    MAX_REQUIREMENTS,
    MAX_WORK_ITEMS,
    ORIGINS,
    FactoryValidationError,
    budget,
    get_engagement,
    hours_to_x100,
    replace_requirements,
    replace_work_items,
)

SOURCES = ("agent", "user")
MAX_DRAFTS = 50
MAX_TASK_HOURS_X100 = 1_600  # mismo límite que se pide al modelo (assist.WORK_TASK)
# ASSUMPTION: un total más de 3 veces por encima o por debajo de la mediana de tus encargos
# anteriores merece revisarse. Con menos de 3 encargos no hay comparación.
HISTORY_MIN_SAMPLES = 3
HISTORY_FACTOR = 3
HISTORY_STATUSES = ("propuesta", "en_curso", "entregado")
REQUIRED_PHASES = {
    "pruebas": ("prueba", "test", "qa", "calidad", "verificacion"),
    "despliegue": ("despliegue", "deploy", "puesta en produccion", "publicacion", "entrega"),
}


class QuoteDraftNotFoundError(Exception):
    pass


class QuoteDraftConflictError(Exception):
    """Mensaje apto para el usuario (409)."""


# --- forma ------------------------------------------------------------------------------------


def _line(value: Any, field: str, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise FactoryValidationError(f"Falta {field}")
    if len(text) > limit:
        raise FactoryValidationError(f"{field.capitalize()}: máximo {limit} caracteres")
    return text


def normalize(
    requirements: list[dict[str, Any]], work_items: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Valida y normaliza. `covers` son posiciones (desde 0) en la lista de requisitos."""
    if len(requirements) > MAX_REQUIREMENTS:
        raise FactoryValidationError(f"Máximo {MAX_REQUIREMENTS} requisitos")
    if not work_items:
        raise FactoryValidationError("El borrador necesita al menos una tarea")
    if len(work_items) > MAX_WORK_ITEMS:
        raise FactoryValidationError(f"Máximo {MAX_WORK_ITEMS} tareas en el desglose")
    reqs = []
    for item in requirements:
        if item.get("kind") not in KINDS:
            raise FactoryValidationError("Tipo de requisito no válido")
        origin = item.get("origin", "usuario")
        if origin not in ORIGINS:
            raise FactoryValidationError("Origen no válido")
        reqs.append(
            {
                "kind": item["kind"],
                "text": _line(item.get("text"), "el requisito", 1000),
                "origin": origin,
            }
        )
    items = []
    for item in work_items:
        origin = item.get("origin", "usuario")
        if origin not in ORIGINS:
            raise FactoryValidationError("Origen no válido")
        covers = sorted(set(item.get("covers") or []))
        if any(not isinstance(i, int) or not 0 <= i < len(reqs) for i in covers):
            raise FactoryValidationError("Una tarea cubre un requisito que no existe")
        items.append(
            {
                "phase": _line(item.get("phase"), "la fase", 80),
                "description": _line(item.get("description"), "la tarea", 300),
                "hours_x100": hours_to_x100(item.get("hours")),
                "origin": origin,
                "covers": covers,
            }
        )
    return reqs, items


def _digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def engagement_digest(engagement: dict[str, Any]) -> str:
    """Huella de los requisitos y el desglose guardados en el encargo."""
    return _digest(
        {
            "requirements": [
                [r["kind"], r["text"], r["origin"]] for r in engagement["requirements"]
            ],
            "work_items": [
                [w["phase"], w["description"], round(w["hours"] * 100), w["origin"]]
                for w in engagement["work_items"]
            ],
        }
    )


# --- comprobaciones ---------------------------------------------------------------------------


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def _hours(x100: int) -> str:
    return f"{x100 / 100:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def run_checks(
    requirements: list[dict[str, Any]],
    work_items: list[dict[str, Any]],
    history_x100: list[int],
) -> list[dict[str, Any]]:
    """Avisos (`warning`) e información (`info`) sobre un borrador ya normalizado. Puro."""
    checks: list[dict[str, Any]] = []

    def add(code: str, level: str, message: str, refs: list[int] | None = None) -> None:
        checks.append({"code": code, "level": level, "message": message, "refs": refs or []})

    phases = [_fold(w["phase"]) for w in work_items]
    for name, keywords in REQUIRED_PHASES.items():
        if not any(k in phase for phase in phases for k in keywords):
            add("missing_phase", "warning", f"No hay ninguna tarea de {name}")

    functional = [i for i, r in enumerate(requirements) if r["kind"] == "funcional"]
    covered = {i for w in work_items for i in w["covers"]}
    if functional and not covered:
        add(
            "coverage_unknown",
            "info",
            "El desglose no indica qué requisitos cubre cada tarea",
        )
    elif missing := [i for i in functional if i not in covered]:
        add(
            "uncovered_requirement",
            "warning",
            f"{len(missing)} requisito(s) funcional(es) sin ninguna tarea",
            missing,
        )

    if large := [i for i, w in enumerate(work_items) if w["hours_x100"] > MAX_TASK_HOURS_X100]:
        add(
            "task_too_large",
            "warning",
            f"{len(large)} tarea(s) de más de {_hours(MAX_TASK_HOURS_X100)} h: conviene dividirlas",
            large,
        )

    seen: dict[tuple[str, str], int] = {}
    duplicates = []
    for i, w in enumerate(work_items):
        key = (_fold(w["phase"]), _fold(w["description"]))
        if key in seen:
            duplicates.append(i)
        seen.setdefault(key, i)
    if duplicates:
        add("duplicate_task", "warning", f"{len(duplicates)} tarea(s) repetida(s)", duplicates)

    if questions := [i for i, r in enumerate(requirements) if r["kind"] == "pregunta"]:
        add(
            "open_questions",
            "warning",
            f"{len(questions)} pregunta(s) sin responder por el cliente: pueden cambiar el precio",
            questions,
        )
    if assumptions := [i for i, r in enumerate(requirements) if r["kind"] == "supuesto"]:
        add(
            "assumptions",
            "info",
            f"{len(assumptions)} supuesto(s): conviene confirmarlos en la propuesta",
            assumptions,
        )

    total = sum(w["hours_x100"] for w in work_items)
    if len(history_x100) < HISTORY_MIN_SAMPLES:
        add(
            "history_insufficient",
            "info",
            f"Menos de {HISTORY_MIN_SAMPLES} encargos anteriores: no hay con qué comparar",
        )
    else:
        median = int(statistics.median(history_x100))
        if total > median * HISTORY_FACTOR or total * HISTORY_FACTOR < median:
            add(
                "history_outlier",
                "warning",
                f"{_hours(total)} h frente a una mediana de {_hours(median)} h en "
                f"{len(history_x100)} encargos anteriores",
            )
    return checks


def _history(db: sqlite3.Connection, user_id: str, engagement_id: str) -> list[int]:
    """Horas totales de los encargos anteriores ya presupuestados (una consulta, sin N+1)."""
    marks = ", ".join("?" for _ in HISTORY_STATUSES)
    rows = db.execute(
        f"""
        SELECT SUM(w.hours_x100) FROM factory_engagements e
        JOIN factory_work_items w ON w.engagement_id = e.id
        WHERE e.owner_user_id = ? AND e.id <> ? AND e.status IN ({marks})
        GROUP BY e.id
        """,  # noqa: S608  # nosec B608 - solo marcadores
        (user_id, engagement_id, *HISTORY_STATUSES),
    ).fetchall()
    return [int(r[0]) for r in rows]


# --- borradores -------------------------------------------------------------------------------

_COLUMNS = (
    "id, engagement_id, version, source, run_id, model, requirements_json, work_items_json,"
    " checks_json, digest, base_digest, status, created_at, decided_at"
)


def _public(row: sqlite3.Row, engagement: dict[str, Any], *, full: bool) -> dict[str, Any]:
    items = json.loads(row["work_items_json"])
    checks = json.loads(row["checks_json"])
    hours_x100 = [w["hours_x100"] for w in items]
    data: dict[str, Any] = {
        "id": row["id"],
        "version": row["version"],
        "source": row["source"],
        "model": row["model"],
        "run_id": row["run_id"],
        "status": row["status"],
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
        "hours": sum(hours_x100) / 100,
        "warnings": sum(1 for c in checks if c["level"] == "warning"),
        "stale": row["status"] == "draft" and row["base_digest"] != engagement_digest(engagement),
    }
    if full:
        data["requirements"] = json.loads(row["requirements_json"])
        data["work_items"] = [
            {**{k: v for k, v in w.items() if k != "hours_x100"}, "hours": w["hours_x100"] / 100}
            for w in items
        ]
        data["checks"] = checks
        data["budget"] = budget(
            hours_x100,
            engagement["hourly_rate_cents"],
            engagement["contingency_pct"],
            engagement["vat_bp"],
            [w["phase"] for w in items],
        )
    return data


def create_draft(
    db: sqlite3.Connection,
    user_id: str,
    engagement_id: str,
    requirements: list[dict[str, Any]],
    work_items: list[dict[str, Any]],
    *,
    source: str,
    run_id: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Guarda un borrador nuevo sin tocar el encargo. Espera una transacción de escritura."""
    if source not in SOURCES:
        raise FactoryValidationError("Origen del borrador no válido")
    engagement = get_engagement(db, user_id, engagement_id)  # ajeno: EngagementNotFoundError
    reqs, items = normalize(requirements, work_items)
    count, last = db.execute(
        "SELECT COUNT(*), COALESCE(MAX(version), 0) FROM factory_quote_drafts"
        " WHERE engagement_id = ?",
        (engagement_id,),
    ).fetchone()
    if count >= MAX_DRAFTS:
        raise FactoryValidationError(f"Máximo {MAX_DRAFTS} borradores por encargo")
    checks = run_checks(reqs, items, _history(db, user_id, engagement_id))
    draft_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO factory_quote_drafts (id, engagement_id, version, source, run_id, model,
            requirements_json, work_items_json, checks_json, digest, base_digest, created_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            draft_id,
            engagement_id,
            last + 1,
            source,
            run_id,
            model,
            json.dumps(reqs, ensure_ascii=False),
            json.dumps(items, ensure_ascii=False),
            json.dumps(checks, ensure_ascii=False),
            _digest({"requirements": reqs, "work_items": items}),
            engagement_digest(engagement),
            user_id,
        ),
    )
    return get_draft(db, user_id, engagement_id, draft_id)


def list_drafts(db: sqlite3.Connection, user_id: str, engagement_id: str) -> list[dict[str, Any]]:
    engagement = get_engagement(db, user_id, engagement_id)
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM factory_quote_drafts WHERE engagement_id = ?"  # noqa: S608  # nosec B608
        " ORDER BY version DESC",
        (engagement_id,),
    ).fetchall()
    return [_public(row, engagement, full=False) for row in rows]


def _row(db: sqlite3.Connection, engagement_id: str, draft_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute(
        f"SELECT {_COLUMNS} FROM factory_quote_drafts"  # noqa: S608  # nosec B608
        " WHERE id = ? AND engagement_id = ?",
        (draft_id, engagement_id),
    ).fetchone()
    if row is None:
        raise QuoteDraftNotFoundError(draft_id)
    return row


def get_draft(
    db: sqlite3.Connection, user_id: str, engagement_id: str, draft_id: str
) -> dict[str, Any]:
    engagement = get_engagement(db, user_id, engagement_id)
    return _public(_row(db, engagement_id, draft_id), engagement, full=True)


def _decide(db: sqlite3.Connection, user_id: str, draft_id: str, status: str) -> None:
    db.execute(
        "UPDATE factory_quote_drafts SET status = ?, decided_by = ?,"
        " decided_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'draft'",
        (status, user_id, draft_id),
    )


def apply_draft(
    db: sqlite3.Connection, user_id: str, engagement_id: str, draft_id: str
) -> dict[str, Any]:
    """Copia el borrador al encargo. Solo una persona (la API) llama aquí, nunca el agente.
    Si el encargo cambió desde que se creó el borrador, no se pisa: 409."""
    engagement = get_engagement(db, user_id, engagement_id)
    row = _row(db, engagement_id, draft_id)
    if row["status"] != "draft":
        raise QuoteDraftConflictError("El borrador ya se aplicó o se descartó")
    if row["base_digest"] != engagement_digest(engagement):
        raise QuoteDraftConflictError(
            "El encargo ha cambiado desde que se creó el borrador: crea uno nuevo"
        )
    items = json.loads(row["work_items_json"])
    replace_requirements(db, user_id, engagement_id, json.loads(row["requirements_json"]))
    replace_work_items(
        db,
        user_id,
        engagement_id,
        [
            {
                "phase": w["phase"],
                "description": w["description"],
                "hours": w["hours_x100"] / 100,
                "origin": w["origin"],
            }
            for w in items
        ],
    )
    _decide(db, user_id, draft_id, "applied")
    return get_engagement(db, user_id, engagement_id)


def discard_draft(db: sqlite3.Connection, user_id: str, engagement_id: str, draft_id: str) -> None:
    get_engagement(db, user_id, engagement_id)
    if _row(db, engagement_id, draft_id)["status"] != "draft":
        raise QuoteDraftConflictError("El borrador ya se aplicó o se descartó")
    _decide(db, user_id, draft_id, "discarded")


__all__ = [
    "QuoteDraftConflictError",
    "QuoteDraftNotFoundError",
    "apply_draft",
    "create_draft",
    "discard_draft",
    "engagement_digest",
    "get_draft",
    "list_drafts",
    "normalize",
    "run_checks",
]
