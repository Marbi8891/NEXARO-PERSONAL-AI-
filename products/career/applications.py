"""Ofertas y candidaturas del Career Assistant (ADR-0037).

Cada oferta tiene una candidatura (1:1 por ahora): la oferta guarda el texto y los datos
extraídos; la candidatura, el estado y el seguimiento. Borrar la candidatura borra su oferta.
El análisis guardado es inmutable: cada «Guardar análisis» añade uno nuevo (historial).
"""

import hashlib
import json
import re
import sqlite3
import uuid
from typing import Any

from products.career import matching
from products.career.profile import (
    CareerNotFoundError,
    CareerValidationError,
    clean_text,
    empty_profile,
    evidence_item_ids,
    stored_profile,
)

STATUSES = (
    "detectada",
    "pendiente_analisis",
    "analizada",
    "cv_preparado",
    "candidatura_preparada",
    "aplicada",
    "entrevista",
    "segunda_entrevista",
    "oferta_recibida",
    "rechazada",
    "descartada",
    "cerrada",
)
ACTIVE = frozenset(STATUSES[:9])
SOURCES = ("paste", "manual", "url", "file", "jobradar")
MODALITIES = ("remote", "hybrid", "onsite")
IMPORTANCE = ("obligatorio", "valorable")
CATEGORIES = tuple(matching.BLOCK)
MAX_OFFER_TEXT = 60_000
MAX_APPLICATIONS = 1000
MAX_REQUIREMENTS = 60
_DATE = re.compile(r"^[12]\d{3}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

OFFER_TEXT = {
    "company": 200,
    "title": 200,
    "location": 200,
    "sector": 120,
    "contract_type": 80,
    "workday": 80,
}


class DuplicateOfferError(Exception):
    def __init__(self, application_id: str) -> None:
        super().__init__(application_id)
        self.application_id = application_id


def clean_offer_text(text: str) -> str:
    """Texto plano: sin caracteres de control, saltos normalizados y sin bloques vacíos largos.
    La oferta es contenido NO fiable: nunca se interpreta como HTML ni como instrucciones."""
    text = _CONTROL.sub("", str(text or "")).replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise CareerValidationError("Pega el texto de la oferta")
    if len(text) > MAX_OFFER_TEXT:
        raise CareerValidationError(f"La oferta supera los {MAX_OFFER_TEXT} caracteres")
    return text


def offer_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest()


def _clean_offer_fields(data: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for field, limit in OFFER_TEXT.items():
        if field in data:
            clean[field] = clean_text(data[field], field, limit)
    if "modality" in data:
        if data["modality"] not in (None, "", *MODALITIES):
            raise CareerValidationError("Modalidad no válida")
        clean["modality"] = data["modality"] or None
    for field in ("salary_min_cents", "salary_max_cents"):
        if field in data:
            value = data[field]
            if value is not None and not 0 <= int(value) <= 100_000_000:
                raise CareerValidationError("Salario fuera de rango")
            clean[field] = None if value is None else int(value)
    if "requires_vehicle" in data:
        clean["requires_vehicle"] = (
            None if data["requires_vehicle"] is None else bool(data["requires_vehicle"])
        )
    return clean


def _clean_application_fields(data: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if "status" in data:
        if data["status"] not in STATUSES:
            raise CareerValidationError("Estado no válido")
        clean["status"] = data["status"]
    for field in ("applied_on", "follow_up_on"):
        if field in data:
            value = data[field] or None
            if value is not None and not _DATE.match(str(value)):
                raise CareerValidationError("Fecha con formato AAAA-MM-DD")
            clean[field] = value
    if "expected_salary_cents" in data:
        value = data["expected_salary_cents"]
        if value is not None and not 0 <= int(value) <= 100_000_000:
            raise CareerValidationError("Salario fuera de rango")
        clean["expected_salary_cents"] = None if value is None else int(value)
    if "next_step" in data:
        clean["next_step"] = clean_text(data["next_step"], "el próximo paso", 300)
    if "notes" in data:
        clean["notes"] = clean_text(data["notes"], "las notas", 10_000)
    if "project_id" in data:
        clean["project_id"] = data["project_id"] or None
    return clean


def _event(db: sqlite3.Connection, application_id: str, before: str | None, after: str) -> None:
    db.execute(
        "INSERT INTO career_application_events (application_id, from_status, to_status)"
        " VALUES (?, ?, ?)",
        (application_id, before, after),
    )


def create_application(
    db: sqlite3.Connection, user_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    text = clean_offer_text(data.get("raw_text", ""))
    source = data.get("source") or "paste"
    if source not in SOURCES:
        raise CareerValidationError("Origen no válido")
    url = clean_text(data.get("url"), "la URL", 2000) or None
    if url and not re.match(r"^https?://", url, re.I):
        raise CareerValidationError("La URL debe empezar por http:// o https://")
    digest = offer_hash(text)
    existing = db.execute(
        "SELECT a.id FROM career_offers o JOIN career_applications a ON a.offer_id = o.id"
        " WHERE o.owner_user_id = ? AND o.sha256 = ?",
        (user_id, digest),
    ).fetchone()
    if existing is not None:
        raise DuplicateOfferError(existing["id"])
    (count,) = db.execute(
        "SELECT COUNT(*) FROM career_applications WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_APPLICATIONS:
        raise CareerValidationError(f"Máximo {MAX_APPLICATIONS} candidaturas")
    fields = _clean_offer_fields(data)
    offer_id, application_id = str(uuid.uuid4()), str(uuid.uuid4())
    columns = ["id", "owner_user_id", "source", "url", "raw_text", "sha256", *fields]
    db.execute(
        f"INSERT INTO career_offers ({', '.join(columns)})"  # noqa: S608  # nosec B608 - columnas fijas
        f" VALUES ({', '.join('?' for _ in columns)})",
        (offer_id, user_id, source, url, text, digest, *fields.values()),
    )
    status = "detectada" if source == "jobradar" else "pendiente_analisis"
    db.execute(
        "INSERT INTO career_applications (id, owner_user_id, offer_id, status) VALUES (?, ?, ?, ?)",
        (application_id, user_id, offer_id, status),
    )
    _event(db, application_id, None, status)
    return get_application(db, user_id, application_id)


def application_for_url(db: sqlite3.Connection, user_id: str, *urls: str) -> str | None:
    """Candidatura del usuario cuya oferta tiene alguno de esos enlaces (para no duplicar)."""
    wanted = [u for u in urls if u]
    if not wanted:
        return None
    placeholders = ", ".join("?" for _ in wanted)
    row = db.execute(
        "SELECT a.id FROM career_offers o JOIN career_applications a ON a.offer_id = o.id"  # noqa: S608  # nosec B608 - columnas fijas
        f" WHERE o.owner_user_id = ? AND o.url IN ({placeholders})",
        (user_id, *wanted),
    ).fetchone()
    return None if row is None else str(row["id"])


def list_applications(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    """Lista con la última puntuación: una consulta (sin N+1)."""
    rows = db.execute(
        """
        SELECT a.id, a.status, a.next_step, a.follow_up_on, a.applied_on, a.updated_at,
               o.company, o.title, o.location, o.modality,
               (SELECT m.overall FROM career_matches m WHERE m.application_id = a.id
                ORDER BY m.id DESC LIMIT 1) AS overall
        FROM career_applications a JOIN career_offers o ON o.id = a.offer_id
        WHERE a.owner_user_id = ?
        ORDER BY a.updated_at DESC, a.id
        """,
        (user_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def _row(db: sqlite3.Connection, user_id: str, application_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT * FROM career_applications WHERE id = ? AND owner_user_id = ?",
        (application_id, user_id),
    ).fetchone()
    if row is None:
        raise CareerNotFoundError(application_id)
    return dict(row)


def requirements_of(db: sqlite3.Connection, offer_id: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.execute(
            "SELECT position, importance, category, text, origin FROM career_offer_requirements"
            " WHERE offer_id = ? ORDER BY position",
            (offer_id,),
        )
    ]


def get_application(db: sqlite3.Connection, user_id: str, application_id: str) -> dict[str, Any]:
    application = _row(db, user_id, application_id)
    offer = dict(
        db.execute(
            "SELECT * FROM career_offers WHERE id = ?", (application["offer_id"],)
        ).fetchone()
    )
    del offer["owner_user_id"]
    if offer["requires_vehicle"] is not None:
        offer["requires_vehicle"] = bool(offer["requires_vehicle"])
    match_row = db.execute(
        "SELECT * FROM career_matches WHERE application_id = ? ORDER BY id DESC LIMIT 1",
        (application_id,),
    ).fetchone()
    match = None
    if match_row is not None:
        stored = json.loads(match_row["breakdown"])
        entries = json.loads(match_row["requirements"])
        key, label = matching.tier(match_row["overall"])
        match = {
            "id": match_row["id"],
            "overall": match_row["overall"],
            "tier": key,
            "tier_label": label,
            "recommendation": match_row["recommendation"],
            "algorithm_version": match_row["algorithm_version"],
            "model": match_row["model"],
            "created_at": match_row["created_at"],
            **stored,
            "requirements": entries,
            **matching.summarize(entries),
        }
    events = [
        dict(r)
        for r in db.execute(
            "SELECT from_status, to_status, created_at FROM career_application_events"
            " WHERE application_id = ? ORDER BY id",
            (application_id,),
        )
    ]
    del application["owner_user_id"]
    requirements = requirements_of(db, offer["id"])
    return {
        **application,
        "offer": {
            **offer,
            "requirements": requirements,
            "requirements_revision": requirements_revision(requirements),
        },
        "match": match,
        "events": events,
    }


def update_application(
    db: sqlite3.Connection, user_id: str, application_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    current = _row(db, user_id, application_id)
    app_fields = _clean_application_fields(data)
    offer_fields = _clean_offer_fields(data.get("offer") or {})
    if offer_fields:
        merged = {
            **dict(
                db.execute(
                    "SELECT salary_min_cents, salary_max_cents FROM career_offers WHERE id = ?",
                    (current["offer_id"],),
                ).fetchone()
            ),
            **offer_fields,
        }
        low, high = merged["salary_min_cents"], merged["salary_max_cents"]
        if low is not None and high is not None and high < low:
            raise CareerValidationError("El salario máximo es menor que el mínimo")
        db.execute(
            f"UPDATE career_offers SET {', '.join(f'{k} = ?' for k in offer_fields)} WHERE id = ?",  # noqa: S608  # nosec B608 - columnas fijas
            (*offer_fields.values(), current["offer_id"]),
        )
    if app_fields:
        db.execute(
            f"UPDATE career_applications SET {', '.join(f'{k} = ?' for k in app_fields)},"  # noqa: S608  # nosec B608 - columnas fijas
            " updated_at = CURRENT_TIMESTAMP WHERE id = ? AND owner_user_id = ?",
            (*app_fields.values(), application_id, user_id),
        )
        if "status" in app_fields and app_fields["status"] != current["status"]:
            _event(db, application_id, current["status"], app_fields["status"])
    elif offer_fields:
        _touch(db, application_id)
    return get_application(db, user_id, application_id)


def _touch(db: sqlite3.Connection, application_id: str) -> None:
    db.execute(
        "UPDATE career_applications SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (application_id,),
    )


def delete_application(db: sqlite3.Connection, user_id: str, application_id: str) -> None:
    """Borra la candidatura y su oferta (con requisitos, análisis e historial)."""
    application = _row(db, user_id, application_id)
    db.execute(
        "DELETE FROM career_offers WHERE id = ? AND owner_user_id = ?",
        (application["offer_id"], user_id),
    )


def replace_requirements(
    db: sqlite3.Connection, user_id: str, application_id: str, items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Sustituye la lista entera. Los análisis ya guardados conservan su copia de los requisitos."""
    application = _row(db, user_id, application_id)
    if len(items) > MAX_REQUIREMENTS:
        raise CareerValidationError(f"Máximo {MAX_REQUIREMENTS} requisitos")
    rows = []
    for position, item in enumerate(items, start=1):
        if item.get("importance") not in IMPORTANCE:
            raise CareerValidationError("Importancia no válida")
        if item.get("category") not in CATEGORIES:
            raise CareerValidationError("Categoría no válida")
        origin = item.get("origin", "usuario")
        if origin not in ("ia", "usuario"):
            raise CareerValidationError("Origen no válido")
        rows.append(
            (
                application["offer_id"],
                position,
                item["importance"],
                item["category"],
                clean_text(item.get("text"), "el requisito", 500, required=True),
                origin,
            )
        )
    db.execute(
        "DELETE FROM career_offer_requirements WHERE offer_id = ?", (application["offer_id"],)
    )
    db.executemany(
        "INSERT INTO career_offer_requirements"
        " (offer_id, position, importance, category, text, origin)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        rows,
    )
    _touch(db, application_id)
    return get_application(db, user_id, application_id)


def set_extracted_model(
    db: sqlite3.Connection, application: dict[str, Any], model: str | None
) -> None:
    db.execute(
        "UPDATE career_offers SET extracted_model = ? WHERE id = ?",
        (model, application["offer_id"]),
    )


def requirements_revision(requirements: list[dict[str, Any]]) -> str:
    """Huella de los requisitos tal como se puntúan (posición, importancia, categoría y texto).
    Cambia si se sustituye un requisito aunque el número y las posiciones sigan iguales."""
    canonical = json.dumps(
        [[r["position"], r["importance"], r["category"], r["text"]] for r in requirements],
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def save_match(
    db: sqlite3.Connection,
    user_id: str,
    application_id: str,
    verdicts: list[dict[str, Any]],
    model: str | None,
    revision: str,
) -> dict[str, Any]:
    """Valida los veredictos (requisitos de esta oferta, evidencias del perfil del usuario),
    calcula la puntuación en código y guarda un análisis nuevo. `revision`: la de los requisitos
    que la persona revisó; si ya no coincide, los veredictos serían de otros requisitos."""
    application = get_application(db, user_id, application_id)
    requirements = application["offer"]["requirements"]
    if not requirements:
        raise CareerValidationError("Guarda primero los requisitos de la oferta")
    if revision != application["offer"]["requirements_revision"]:
        raise CareerValidationError(
            "Los requisitos han cambiado desde que se hizo el análisis: vuelve a analizarlo"
        )
    positions = {r["position"] for r in requirements}
    by_position: dict[int, dict[str, Any]] = {}
    evidence_ids: set[int] = set()
    for verdict in verdicts:
        position = int(verdict.get("position", 0))
        if position not in positions:
            raise CareerValidationError(f"El requisito R{position} no existe")
        if verdict.get("verdict") not in matching.VERDICTS:
            raise CareerValidationError("Veredicto no válido")
        evidence = {int(i) for i in verdict.get("evidence") or []}
        if verdict["verdict"] in ("cumple", "parcial") and not evidence:
            raise CareerValidationError(
                f"R{position}: «{verdict['verdict']}» necesita al menos una evidencia del perfil"
            )
        evidence_ids |= evidence
        by_position[position] = {
            "verdict": verdict["verdict"],
            "evidence": sorted(evidence),
            "note": clean_text(verdict.get("note"), "la nota", 300),
        }
    unknown = evidence_ids - evidence_item_ids(db, user_id, evidence_ids)
    if unknown:
        raise CareerValidationError(
            "Hay evidencias que no están en tu perfil o están pendientes de verificar"
        )
    profile = stored_profile(db, user_id) or empty_profile()
    result = matching.score(requirements, by_position, application["offer"], profile)
    stored = {
        "breakdown": result["breakdown"],
        "conditions": result["conditions"],
        "reasons": result["reasons"],
    }
    db.execute(
        "INSERT INTO career_matches (application_id, algorithm_version, overall, breakdown,"
        " requirements, recommendation, model) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            application_id,
            result["algorithm_version"],
            result["overall"],
            json.dumps(stored, ensure_ascii=False),
            json.dumps(result["requirements"], ensure_ascii=False),
            result["recommendation"],
            model,
        ),
    )
    if application["status"] in ("detectada", "pendiente_analisis"):
        db.execute(
            "UPDATE career_applications SET status = 'analizada', updated_at = CURRENT_TIMESTAMP"
            " WHERE id = ?",
            (application_id,),
        )
        _event(db, application_id, application["status"], "analizada")
    else:
        _touch(db, application_id)
    return get_application(db, user_id, application_id)
