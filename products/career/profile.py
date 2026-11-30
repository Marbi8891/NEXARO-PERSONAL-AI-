"""Perfil profesional del Career Assistant (ADR-0037).

El perfil es la ÚNICA fuente de hechos para el análisis y, en fases siguientes, para el CV y la
carta. Cada elemento (experiencia, formación, certificación, competencia, idioma, proyecto) tiene
un id que el análisis cita como evidencia. Todo es del usuario: lo ajeno no existe (404).
"""

import json
import re
import sqlite3
from typing import Any

KINDS = ("experience", "education", "certification", "skill", "language", "project")
# Estados y niveles admitidos por tipo: un idioma no tiene «avanzado», una competencia no tiene B2.
STATUS_BY_KIND: dict[str, frozenset[str]] = {
    "experience": frozenset(),
    "education": frozenset({"completed", "in_progress"}),
    "certification": frozenset({"obtained", "in_preparation"}),
    "skill": frozenset(),
    "language": frozenset(),
    "project": frozenset({"active", "completed", "archived"}),
}
LEVEL_BY_KIND: dict[str, frozenset[str]] = {
    "experience": frozenset(),
    "education": frozenset(),
    "certification": frozenset(),
    "skill": frozenset({"basic", "intermediate", "advanced"}),
    "language": frozenset({"A1", "A2", "B1", "B2", "C1", "C2", "native"}),
    "project": frozenset(),
}
MAX_ITEMS = 500
MAX_DETAILS = 20_000
_MONTH = re.compile(r"^[12]\d{3}-(0[1-9]|1[0-2])$")

PROFILE_TEXT = {
    "full_name": 120,
    "headline": 160,
    "summary": 3000,
    "location": 120,
    "phone": 40,
    "email": 254,
    "workday": 80,
    "availability": 120,
}
PROFILE_LISTS = ("links", "desired_roles", "sectors", "contract_types")
PROFILE_FLAGS = ("accepts_remote", "accepts_hybrid", "accepts_onsite")
PROFILE_OPTIONAL_FLAGS = ("has_driving_licence", "has_vehicle")
ITEM_COLUMNS = (
    "id, kind, title, organization, start_month, end_month, status, level, category,"
    " description, details, related_item_id, position, updated_at"
)


class CareerNotFoundError(Exception):
    pass


class CareerValidationError(ValueError):
    """Mensaje apto para el usuario."""


def clean_text(value: Any, field: str, limit: int, *, required: bool = False) -> str:
    text = str(value or "").strip()
    if limit <= 300:
        text = " ".join(text.split())
    if required and not text:
        raise CareerValidationError(f"Falta {field}")
    if len(text) > limit:
        raise CareerValidationError(f"{field.capitalize()}: máximo {limit} caracteres")
    return text


def _string_list(value: Any, field: str, *, max_items: int = 30, max_len: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_items:
        raise CareerValidationError(f"{field.capitalize()}: lista de hasta {max_items} elementos")
    items = [clean_text(v, field, max_len) for v in value]
    return [v for v in items if v]


# ---------------------------------------------------------------------------- perfil


def stored_profile(db: sqlite3.Connection, user_id: str) -> dict[str, Any] | None:
    row = db.execute("SELECT * FROM career_profiles WHERE owner_user_id = ?", (user_id,)).fetchone()
    if row is None:
        return None
    profile = dict(row)
    del profile["owner_user_id"]
    for field in PROFILE_LISTS:
        profile[field] = json.loads(profile[field])
    for field in PROFILE_FLAGS:
        profile[field] = bool(profile[field])
    for field in PROFILE_OPTIONAL_FLAGS:
        profile[field] = None if profile[field] is None else bool(profile[field])
    return profile


def empty_profile() -> dict[str, Any]:
    return {
        **dict.fromkeys(PROFILE_TEXT, ""),
        **{field: [] for field in PROFILE_LISTS},
        **dict.fromkeys(PROFILE_FLAGS, True),
        **dict.fromkeys(PROFILE_OPTIONAL_FLAGS),
        "max_distance_km": None,
        "min_salary_cents": None,
        "updated_at": None,
    }


def get_profile(db: sqlite3.Connection, user_id: str) -> dict[str, Any]:
    """Perfil y elementos en dos consultas. Sin perfil guardado: valores vacíos."""
    return {
        "profile": stored_profile(db, user_id) or empty_profile(),
        "items": list_items(db, user_id),
    }


def save_profile(db: sqlite3.Connection, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Actualización parcial: solo cambia lo que llega."""
    current = stored_profile(db, user_id) or empty_profile()
    merged = dict(current)
    for field, limit in PROFILE_TEXT.items():
        if field in data:
            merged[field] = clean_text(data[field], field, limit)
    for field in PROFILE_LISTS:
        if field in data:
            merged[field] = _string_list(data[field], field)
    for field in PROFILE_FLAGS:
        if field in data and data[field] is not None:
            merged[field] = bool(data[field])
    for field in PROFILE_OPTIONAL_FLAGS:
        if field in data:
            merged[field] = None if data[field] is None else bool(data[field])
    for field, high in (("max_distance_km", 20_000), ("min_salary_cents", 100_000_000)):
        if field in data:
            value = data[field]
            if value is not None and not 0 <= int(value) <= high:
                raise CareerValidationError("Valor fuera de rango")
            merged[field] = None if value is None else int(value)
    if not (merged["accepts_remote"] or merged["accepts_hybrid"] or merged["accepts_onsite"]):
        raise CareerValidationError("Acepta al menos una modalidad de trabajo")
    columns = [*PROFILE_TEXT, *PROFILE_LISTS, *PROFILE_FLAGS, *PROFILE_OPTIONAL_FLAGS]
    columns += ["max_distance_km", "min_salary_cents"]
    values = [
        json.dumps(merged[c], ensure_ascii=False) if c in PROFILE_LISTS else merged[c]
        for c in columns
    ]
    db.execute(
        f"""
        INSERT INTO career_profiles (owner_user_id, {", ".join(columns)})
        VALUES (?, {", ".join("?" for _ in columns)})
        ON CONFLICT (owner_user_id) DO UPDATE SET
            {", ".join(f"{c} = excluded.{c}" for c in columns)}, updated_at = CURRENT_TIMESTAMP
        """,  # noqa: S608 - nombres de columna de una lista fija, no de la petición
        (user_id, *values),
    )
    return get_profile(db, user_id)


# ---------------------------------------------------------------------------- elementos


def _item(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["details"] = json.loads(item["details"])
    return item


def list_items(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        f"SELECT {ITEM_COLUMNS} FROM career_items WHERE owner_user_id = ?"  # noqa: S608
        " ORDER BY kind, position, COALESCE(end_month, '9999-12') DESC, id",
        (user_id,),
    ).fetchall()
    return [_item(r) for r in rows]


def get_item(db: sqlite3.Connection, user_id: str, item_id: int) -> dict[str, Any]:
    row = db.execute(
        f"SELECT {ITEM_COLUMNS} FROM career_items WHERE id = ? AND owner_user_id = ?",  # noqa: S608
        (item_id, user_id),
    ).fetchone()
    if row is None:
        raise CareerNotFoundError(item_id)
    return _item(row)


def _details(value: Any) -> dict[str, Any]:
    """Campos propios de cada tipo (responsabilidades, logros, tecnologías, URL...): texto o
    listas de texto; nada anidado."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > 20:
        raise CareerValidationError("Detalles: objeto de hasta 20 campos")
    clean: dict[str, Any] = {}
    for key, raw in value.items():
        name = clean_text(key, "el nombre del detalle", 40, required=True)
        if isinstance(raw, list):
            clean[name] = _string_list(raw, name, max_items=40, max_len=500)
        else:
            clean[name] = clean_text(raw, name, 2000)
    if len(json.dumps(clean, ensure_ascii=False)) > MAX_DETAILS:
        raise CareerValidationError("Detalles demasiado largos")
    return clean


def _month(value: Any, field: str) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not _MONTH.match(text):
        raise CareerValidationError(f"{field.capitalize()}: formato AAAA-MM")
    return text


def _clean_item(data: dict[str, Any]) -> dict[str, Any]:
    kind = data.get("kind")
    if kind not in KINDS:
        raise CareerValidationError("Tipo de elemento no válido")
    status = data.get("status") or None
    if status is not None and status not in STATUS_BY_KIND[kind]:
        raise CareerValidationError("Estado no válido para este tipo")
    level = data.get("level") or None
    if level is not None and level not in LEVEL_BY_KIND[kind]:
        raise CareerValidationError("Nivel no válido para este tipo")
    start = _month(data.get("start_month"), "la fecha de inicio")
    end = _month(data.get("end_month"), "la fecha de fin")
    if start and end and end < start:
        raise CareerValidationError("La fecha de fin es anterior a la de inicio")
    related = data.get("related_item_id")
    return {
        "kind": kind,
        "title": clean_text(data.get("title"), "el título", 200, required=True),
        "organization": clean_text(data.get("organization"), "la organización", 200),
        "start_month": start,
        "end_month": end,
        "status": status,
        "level": level,
        "category": clean_text(data.get("category"), "la categoría", 60),
        "description": clean_text(data.get("description"), "la descripción", 4000),
        "details": _details(data.get("details")),
        "related_item_id": None if related in (None, "") else int(related),
        "position": int(data.get("position") or 0),
    }


def _check_related(db: sqlite3.Connection, user_id: str, item: dict[str, Any]) -> None:
    if item["related_item_id"] is not None:
        try:
            get_item(db, user_id, item["related_item_id"])
        except CareerNotFoundError:
            raise CareerValidationError("El elemento relacionado no existe") from None


def create_item(db: sqlite3.Connection, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    item = _clean_item(data)
    (count,) = db.execute(
        "SELECT COUNT(*) FROM career_items WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_ITEMS:
        raise CareerValidationError(f"Máximo {MAX_ITEMS} elementos en el perfil")
    _check_related(db, user_id, item)
    cursor = db.execute(
        """
        INSERT INTO career_items (owner_user_id, kind, title, organization, start_month,
            end_month, status, level, category, description, details, related_item_id, position)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            item["kind"],
            item["title"],
            item["organization"],
            item["start_month"],
            item["end_month"],
            item["status"],
            item["level"],
            item["category"],
            item["description"],
            json.dumps(item["details"], ensure_ascii=False),
            item["related_item_id"],
            item["position"],
        ),
    )
    return get_item(db, user_id, int(cursor.lastrowid or 0))


def update_item(
    db: sqlite3.Connection, user_id: str, item_id: int, data: dict[str, Any]
) -> dict[str, Any]:
    current = get_item(db, user_id, item_id)
    item = _clean_item({**current, **data, "kind": current["kind"]})  # el tipo no cambia
    if item["related_item_id"] == item_id:
        raise CareerValidationError("Un elemento no puede apoyarse en sí mismo")
    _check_related(db, user_id, item)
    db.execute(
        """
        UPDATE career_items SET title = ?, organization = ?, start_month = ?, end_month = ?,
            status = ?, level = ?, category = ?, description = ?, details = ?,
            related_item_id = ?, position = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ? AND owner_user_id = ?
        """,
        (
            item["title"],
            item["organization"],
            item["start_month"],
            item["end_month"],
            item["status"],
            item["level"],
            item["category"],
            item["description"],
            json.dumps(item["details"], ensure_ascii=False),
            item["related_item_id"],
            item["position"],
            item_id,
            user_id,
        ),
    )
    return get_item(db, user_id, item_id)


def delete_item(db: sqlite3.Connection, user_id: str, item_id: int) -> None:
    get_item(db, user_id, item_id)
    db.execute("DELETE FROM career_items WHERE id = ? AND owner_user_id = ?", (item_id, user_id))


def owned_item_ids(db: sqlite3.Connection, user_id: str, ids: set[int]) -> set[int]:
    """Los ids de la lista que existen y son del usuario (una consulta)."""
    if not ids:
        return set()
    placeholders = ", ".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT id FROM career_items WHERE owner_user_id = ? AND id IN ({placeholders})",  # noqa: S608
        (user_id, *sorted(ids)),
    ).fetchall()
    return {int(r["id"]) for r in rows}


# ---------------------------------------------------------------------------- derechos


def export_all(db: sqlite3.Connection, user_id: str) -> dict[str, Any]:
    """Todo lo del Career Assistant del usuario. Una consulta por tabla (sin N+1)."""
    offers = {
        r["id"]: {k: r[k] for k in r.keys() if k != "owner_user_id"}  # noqa: SIM118
        for r in db.execute("SELECT * FROM career_offers WHERE owner_user_id = ?", (user_id,))
    }
    for offer in offers.values():
        offer["requirements"] = []
    for r in db.execute(
        "SELECT r.offer_id, r.position, r.importance, r.category, r.text, r.origin"
        " FROM career_offer_requirements r JOIN career_offers o ON o.id = r.offer_id"
        " WHERE o.owner_user_id = ? ORDER BY r.offer_id, r.position",
        (user_id,),
    ):
        offers[r["offer_id"]]["requirements"].append(
            {k: r[k] for k in r.keys() if k != "offer_id"}  # noqa: SIM118
        )
    applications = {
        r["id"]: {
            **{k: r[k] for k in r.keys() if k != "owner_user_id"},  # noqa: SIM118
            "matches": [],
            "events": [],
        }
        for r in db.execute("SELECT * FROM career_applications WHERE owner_user_id = ?", (user_id,))
    }
    for r in db.execute(
        "SELECT m.* FROM career_matches m JOIN career_applications a ON a.id = m.application_id"
        " WHERE a.owner_user_id = ? ORDER BY m.id",
        (user_id,),
    ):
        match = dict(r)
        match["breakdown"] = json.loads(match["breakdown"])
        match["requirements"] = json.loads(match["requirements"])
        applications[match.pop("application_id")]["matches"].append(match)
    for r in db.execute(
        "SELECT e.application_id, e.from_status, e.to_status, e.created_at"
        " FROM career_application_events e JOIN career_applications a ON a.id = e.application_id"
        " WHERE a.owner_user_id = ? ORDER BY e.id",
        (user_id,),
    ):
        event = dict(r)
        applications[event.pop("application_id")]["events"].append(event)
    return {
        "format": "nexaro-career-export",
        "version": 1,
        **get_profile(db, user_id),
        "offers": list(offers.values()),
        "applications": list(applications.values()),
    }


def delete_all(db: sqlite3.Connection, user_id: str) -> None:
    """Borra perfil, elementos, ofertas y candidaturas (las cascadas hacen el resto). Los
    documentos de Writing son del usuario y se conservan."""
    db.execute("DELETE FROM career_offers WHERE owner_user_id = ?", (user_id,))
    db.execute("DELETE FROM career_items WHERE owner_user_id = ?", (user_id,))
    db.execute("DELETE FROM career_profiles WHERE owner_user_id = ?", (user_id,))
