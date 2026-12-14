"""Fábrica de software, fase 1: encargos de clientes (ADR-0036).

Encargo → brief → requisitos → desglose con horas → presupuesto → propuesta en Writing. Todo es
del usuario que lo crea: un encargo ajeno no existe (EngagementNotFoundError, 404). El
presupuesto lo calcula el código con enteros (céntimos y centésimas de hora) y Decimal para los
porcentajes, redondeando a céntimo una sola vez por concepto (ROUND_HALF_UP). La IA solo propone
requisitos y desgloses (assist.py); el usuario los revisa y guarda.

Organización (ADR-EAP-004 §7, migración 0037): opcional y solo de contexto. Quién ve el encargo lo
sigue decidiendo `owner_user_id`; la organización es la que usará el motor de EAP para lanzar
ejecuciones sobre él. Al crear, si no se indica, se usa la única organización activa del usuario
(con varias o ninguna queda vacía: no se adivina).
"""

import sqlite3
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

STATUSES = ("brief", "requisitos", "presupuesto", "propuesta", "en_curso", "entregado", "cancelado")
KINDS = ("funcional", "no_funcional", "supuesto", "pregunta")
ORIGINS = ("ia", "usuario")
MAX_ENGAGEMENTS = 200
MAX_REQUIREMENTS = 100
MAX_WORK_ITEMS = 200
MAX_BRIEF = 20_000

_SELECT_ONE = (
    "SELECT id, organization_id, project_id, client_name, title, brief, status, hourly_rate_cents,"
    " contingency_pct, vat_bp, proposal_document_id, created_at, updated_at"
    " FROM factory_engagements WHERE id = ? AND owner_user_id = ?"
)


class EngagementNotFoundError(Exception):
    pass


class FactoryValidationError(ValueError):
    """Mensaje apto para el usuario."""


class OrganizationNotFoundError(Exception):
    """La organización no existe, está desactivada o el usuario no pertenece a ella (404)."""


_ACTIVE_ORGS = (
    "SELECT m.organization_id FROM memberships m JOIN organizations o ON o.id = m.organization_id"
    " WHERE m.user_id = ? AND m.status = 'active' AND o.status = 'active'"
)


def _check_organization(db: sqlite3.Connection, user_id: str, organization_id: str | None) -> None:
    """Solo se asigna una organización a la que el usuario pertenece ahora, activa."""
    if organization_id is None:
        return
    row = db.execute(f"{_ACTIVE_ORGS} AND m.organization_id = ?", (user_id, organization_id))
    if row.fetchone() is None:
        raise OrganizationNotFoundError(organization_id)


def _default_organization(db: sqlite3.Connection, user_id: str) -> str | None:
    rows = db.execute(f"{_ACTIVE_ORGS} LIMIT 2", (user_id,)).fetchall()
    return str(rows[0][0]) if len(rows) == 1 else None


def _text(value: Any, field: str, limit: int, *, required: bool = True) -> str:
    text = " ".join(str(value or "").split()) if limit <= 1000 else str(value or "").strip()
    if required and not text:
        raise FactoryValidationError(f"Falta {field}")
    if len(text) > limit:
        raise FactoryValidationError(f"{field.capitalize()}: máximo {limit} caracteres")
    return text


def _get_row(db: sqlite3.Connection, user_id: str, engagement_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute(_SELECT_ONE, (engagement_id, user_id)).fetchone()
    if row is None:
        raise EngagementNotFoundError(engagement_id)
    return row


def _clean(data: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if not partial or "client_name" in data:
        clean["client_name"] = _text(data.get("client_name"), "el cliente", 120)
    if not partial or "title" in data:
        clean["title"] = _text(data.get("title"), "el título", 160)
    if not partial or "brief" in data:
        clean["brief"] = _text(data.get("brief"), "el brief", MAX_BRIEF, required=False)
    if "status" in data:
        if data["status"] not in STATUSES:
            raise FactoryValidationError("Estado no válido")
        clean["status"] = data["status"]
    for field, low, high in (
        ("hourly_rate_cents", 0, 100_000_000),
        ("contingency_pct", 0, 100),
        ("vat_bp", 0, 10_000),
    ):
        if field in data and data[field] is not None:
            value = int(data[field])
            if not low <= value <= high:
                raise FactoryValidationError("Importe o porcentaje fuera de rango")
            clean[field] = value
    if "project_id" in data:
        clean["project_id"] = data["project_id"] or None
    if "organization_id" in data:
        clean["organization_id"] = data["organization_id"] or None
    return clean


def create_engagement(
    db: sqlite3.Connection,
    user_id: str,
    data: dict[str, Any],
    defaults: dict[str, int],
) -> dict[str, Any]:
    """`defaults`: tarifa, imprevistos e IVA iniciales (configuración). `project_id` opcional:
    quien llama comprueba que es propio (la API, con 404); el trigger de la base lo garantiza."""
    clean = _clean(data, partial=False)
    (count,) = db.execute(
        "SELECT COUNT(*) FROM factory_engagements WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_ENGAGEMENTS:
        raise FactoryValidationError(f"Máximo {MAX_ENGAGEMENTS} encargos por usuario")
    if "organization_id" in clean:
        organization_id = clean["organization_id"]
        _check_organization(db, user_id, organization_id)
    else:
        organization_id = _default_organization(db, user_id)
    values = {**defaults, **{k: v for k, v in clean.items() if k in defaults}}
    engagement_id = str(uuid.uuid4())
    db.execute(
        """
        INSERT INTO factory_engagements (id, owner_user_id, organization_id, project_id,
                                         client_name, title, brief, hourly_rate_cents,
                                         contingency_pct, vat_bp)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            engagement_id,
            user_id,
            organization_id,
            clean.get("project_id"),
            clean["client_name"],
            clean["title"],
            clean["brief"],
            values["hourly_rate_cents"],
            values["contingency_pct"],
            values["vat_bp"],
        ),
    )
    return get_engagement(db, user_id, engagement_id)


def list_engagements(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    """Lista con el total de horas: una sola consulta (sin N+1)."""
    rows = db.execute(
        """
        SELECT e.id, e.client_name, e.title, e.status, e.organization_id, e.project_id,
               e.updated_at,
               COALESCE(SUM(w.hours_x100), 0) AS hours_x100
        FROM factory_engagements e LEFT JOIN factory_work_items w ON w.engagement_id = e.id
        WHERE e.owner_user_id = ?
        GROUP BY e.id ORDER BY e.updated_at DESC, e.title
        """,
        (user_id,),
    ).fetchall()
    return [
        {**{k: r[k] for k in r.keys() if k != "hours_x100"}, "hours": r["hours_x100"] / 100}  # noqa: SIM118
        for r in rows
    ]


def get_engagement(db: sqlite3.Connection, user_id: str, engagement_id: str) -> dict[str, Any]:
    engagement = dict(_get_row(db, user_id, engagement_id))
    requirements = [
        dict(r)
        for r in db.execute(
            "SELECT id, kind, text, origin FROM factory_requirements"
            " WHERE engagement_id = ? ORDER BY position",
            (engagement_id,),
        )
    ]
    items = [
        {**dict(r), "hours": r["hours_x100"] / 100}
        for r in db.execute(
            "SELECT id, phase, description, hours_x100, origin FROM factory_work_items"
            " WHERE engagement_id = ? ORDER BY position",
            (engagement_id,),
        )
    ]
    for item in items:
        del item["hours_x100"]
    return {
        **engagement,
        "requirements": requirements,
        "work_items": items,
        "budget": budget(
            [round(i["hours"] * 100) for i in items],
            engagement["hourly_rate_cents"],
            engagement["contingency_pct"],
            engagement["vat_bp"],
            [i["phase"] for i in items],
        ),
    }


def update_engagement(
    db: sqlite3.Connection, user_id: str, engagement_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    current = dict(_get_row(db, user_id, engagement_id))
    clean = _clean(data, partial=True)
    if clean.get("organization_id") not in (None, current["organization_id"]):
        _check_organization(db, user_id, clean["organization_id"])
    merged = {**current, **clean}
    db.execute(
        """
        UPDATE factory_engagements SET client_name = ?, title = ?, brief = ?, status = ?,
               hourly_rate_cents = ?, contingency_pct = ?, vat_bp = ?, project_id = ?,
               organization_id = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND owner_user_id = ?
        """,
        (
            merged["client_name"],
            merged["title"],
            merged["brief"],
            merged["status"],
            merged["hourly_rate_cents"],
            merged["contingency_pct"],
            merged["vat_bp"],
            merged["project_id"],
            merged["organization_id"],
            engagement_id,
            user_id,
        ),
    )
    return get_engagement(db, user_id, engagement_id)


def delete_engagement(db: sqlite3.Connection, user_id: str, engagement_id: str) -> None:
    _get_row(db, user_id, engagement_id)
    db.execute(
        "DELETE FROM factory_engagements WHERE id = ? AND owner_user_id = ?",
        (engagement_id, user_id),
    )


def replace_requirements(
    db: sqlite3.Connection, user_id: str, engagement_id: str, items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Sustituye la lista entera (la interfaz edita la lista y la guarda de una vez)."""
    _get_row(db, user_id, engagement_id)
    if len(items) > MAX_REQUIREMENTS:
        raise FactoryValidationError(f"Máximo {MAX_REQUIREMENTS} requisitos")
    rows = []
    for position, item in enumerate(items):
        if item.get("kind") not in KINDS:
            raise FactoryValidationError("Tipo de requisito no válido")
        origin = item.get("origin", "usuario")
        if origin not in ORIGINS:
            raise FactoryValidationError("Origen no válido")
        rows.append(
            (
                engagement_id,
                position,
                item["kind"],
                _text(item.get("text"), "el requisito", 1000),
                origin,
            )
        )
    db.execute("DELETE FROM factory_requirements WHERE engagement_id = ?", (engagement_id,))
    db.executemany(
        "INSERT INTO factory_requirements (engagement_id, position, kind, text, origin)"
        " VALUES (?, ?, ?, ?, ?)",
        rows,
    )
    _touch(db, engagement_id)
    return get_engagement(db, user_id, engagement_id)


def hours_to_x100(value: Any) -> int:
    try:
        hours = Decimal(str(value).replace(",", "."))
    except ArithmeticError:
        raise FactoryValidationError("Horas no válidas") from None
    if not hours.is_finite() or not Decimal("0.01") <= hours <= Decimal(1000):
        raise FactoryValidationError("Las horas deben estar entre 0,01 y 1000")
    return int((hours * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def replace_work_items(
    db: sqlite3.Connection, user_id: str, engagement_id: str, items: list[dict[str, Any]]
) -> dict[str, Any]:
    _get_row(db, user_id, engagement_id)
    if len(items) > MAX_WORK_ITEMS:
        raise FactoryValidationError(f"Máximo {MAX_WORK_ITEMS} tareas en el desglose")
    rows = []
    for position, item in enumerate(items):
        origin = item.get("origin", "usuario")
        if origin not in ORIGINS:
            raise FactoryValidationError("Origen no válido")
        rows.append(
            (
                engagement_id,
                position,
                _text(item.get("phase"), "la fase", 80),
                _text(item.get("description"), "la tarea", 300),
                hours_to_x100(item.get("hours")),
                origin,
            )
        )
    db.execute("DELETE FROM factory_work_items WHERE engagement_id = ?", (engagement_id,))
    db.executemany(
        "INSERT INTO factory_work_items (engagement_id, position, phase, description, hours_x100,"
        " origin) VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    _touch(db, engagement_id)
    return get_engagement(db, user_id, engagement_id)


def set_proposal(
    db: sqlite3.Connection, user_id: str, engagement_id: str, document_id: str
) -> None:
    db.execute(
        "UPDATE factory_engagements SET proposal_document_id = ?, updated_at = CURRENT_TIMESTAMP"
        " WHERE id = ? AND owner_user_id = ?",
        (document_id, engagement_id, user_id),
    )


def _touch(db: sqlite3.Connection, engagement_id: str) -> None:
    db.execute(
        "UPDATE factory_engagements SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (engagement_id,),
    )


def _cents(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def budget(
    hours_x100: list[int],
    rate_cents: int,
    contingency_pct: int,
    vat_bp: int,
    phases: list[str] | None = None,
) -> dict[str, Any]:
    """Presupuesto: horas por tarifa; imprevistos sobre el subtotal; IVA sobre la base. Cada
    concepto se redondea a céntimo una vez, así que total = base + IVA exactamente."""
    total_x100 = sum(hours_x100)
    subtotal = _cents(Decimal(total_x100) * rate_cents / 100)
    contingency = _cents(Decimal(subtotal) * contingency_pct / 100)
    base = subtotal + contingency
    vat = _cents(Decimal(base) * vat_bp / 10_000)
    by_phase: dict[str, int] = {}
    for phase, hours in zip(phases or [], hours_x100, strict=False):
        by_phase[phase] = by_phase.get(phase, 0) + hours
    return {
        "hours": total_x100 / 100,
        "hourly_rate_cents": rate_cents,
        "subtotal_cents": subtotal,
        "contingency_pct": contingency_pct,
        "contingency_cents": contingency,
        "base_cents": base,
        "vat_bp": vat_bp,
        "vat_cents": vat,
        "total_cents": base + vat,
        "phases": [{"phase": p, "hours": h / 100} for p, h in by_phase.items()],
    }


def euros(cents: int) -> str:
    """1234567 → «12.345,67 €» (formato español)."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    return f"{sign}{whole:,}".replace(",", ".") + f",{part:02d} €"


def _hours(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _md(text: str) -> str:
    """Texto del usuario dentro de una tabla Markdown: sin barras ni saltos que la rompan."""
    return " ".join(text.split()).replace("|", "/")


def proposal_markdown(engagement: dict[str, Any]) -> str:
    """Propuesta comercial determinista a partir de los datos guardados: no inventa nada. El
    texto es un borrador para revisar y completar en Writing."""
    reqs = engagement["requirements"]
    by_kind = {k: [r["text"] for r in reqs if r["kind"] == k] for k in KINDS}
    b = engagement["budget"]
    lines = [
        f"# Propuesta: {engagement['title']}",
        "",
        f"**Cliente:** {engagement['client_name']}",
        "",
        "## Contexto",
        "",
        engagement["brief"] or "[Completar: necesidad del cliente]",
        "",
        "## Alcance",
        "",
    ]
    lines += [f"- {t}" for t in by_kind["funcional"]] or ["[Completar: funcionalidades]"]
    if by_kind["no_funcional"]:
        lines += ["", "### Requisitos de calidad", ""] + [f"- {t}" for t in by_kind["no_funcional"]]
    if by_kind["supuesto"]:
        lines += ["", "### Supuestos", ""] + [f"- {t}" for t in by_kind["supuesto"]]
    if by_kind["pregunta"]:
        lines += ["", "### Pendiente de confirmar con el cliente", ""]
        lines += [f"- {t}" for t in by_kind["pregunta"]]
    lines += ["", "## Plan de trabajo", ""]
    if engagement["work_items"]:
        lines += ["| Fase | Tarea | Horas |", "|---|---|---:|"]
        lines += [
            f"| {_md(i['phase'])} | {_md(i['description'])} | {_hours(i['hours'])} |"
            for i in engagement["work_items"]
        ]
        lines += ["", "| Fase | Horas |", "|---|---:|"]
        lines += [f"| {_md(p['phase'])} | {_hours(p['hours'])} |" for p in b["phases"]]
    else:
        lines.append("[Completar: desglose del trabajo]")
    vat_pct = _hours(b["vat_bp"] / 100)
    lines += [
        "",
        "## Presupuesto",
        "",
        "| Concepto | Importe |",
        "|---|---:|",
        f"| {_hours(b['hours'])} h a {euros(b['hourly_rate_cents'])}/h"
        f" | {euros(b['subtotal_cents'])} |",
        f"| Imprevistos ({b['contingency_pct']} %) | {euros(b['contingency_cents'])} |",
        f"| Base imponible | {euros(b['base_cents'])} |",
        f"| IVA ({vat_pct} %) | {euros(b['vat_cents'])} |",
        f"| **Total** | **{euros(b['total_cents'])}** |",
        "",
        "## Condiciones",
        "",
        "- Validez de la oferta: [Completar, p. ej. 30 días].",
        "- Forma de pago: [Completar].",
        "- Lo no incluido en el alcance se presupuesta aparte.",
        "",
    ]
    return "\n".join(lines)


__all__ = [
    "EngagementNotFoundError",
    "FactoryValidationError",
    "OrganizationNotFoundError",
    "budget",
    "create_engagement",
    "delete_engagement",
    "euros",
    "get_engagement",
    "list_engagements",
    "proposal_markdown",
    "replace_requirements",
    "replace_work_items",
    "set_proposal",
    "update_engagement",
]
