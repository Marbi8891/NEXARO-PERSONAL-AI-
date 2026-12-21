"""Registro de modelos afinados (ADR-TRAIN-005, incremento 6).

Ciclo de vida de un adaptador:

    registered ── publish ──▶ published ── evaluate + approve ──▶ approved ── activate ──▶ active
         │                        │                                   ▲                     │
         └──────── reject ────────┴──────────────────────────────────┘◀──── rollback ──────┘
                                                                          retire (cualquiera)

- publish: sube el adaptador GGUF a Ollama y crea el modelo sobre el base instalado. Publicado
  NO significa en uso: hace falta para poder evaluarlo con quality_eval.py.
- approve: exige una evaluación aprobada (puerta) y la decisión de un administrador.
- activate: como mucho un modelo activo por dataset; el anterior vuelve a `approved`.
- rollback: retira el activo y reactiva el último que estuvo activo antes (o deja el dataset sin
  modelo activo: se vuelve al base).

El historial es la auditoría (target_type = 'training_model'). El uso del modelo activo por el
router llega con el incremento 8.
"""

import hashlib
import json
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from nexaro_core.audit.service import record_event
from nexaro_training.catalog import load_catalog
from nexaro_training.datasets import DatasetError, DatasetNotFoundError
from nexaro_training.ollama import Ollama

NAMESPACE = "nexaro-ft"
_COLUMNS = (
    "m.id, m.job_id, m.dataset_id, d.name AS dataset, m.name, m.base_model_id, m.base_ollama,"
    " m.gguf_path, m.gguf_sha256, m.status, m.evaluation_json, m.created_at, m.published_at,"
    " m.activated_at"
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "modelo"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _model(db: sqlite3.Connection, ref: str) -> dict[str, Any]:
    row: sqlite3.Row | None = db.execute(
        f"SELECT {_COLUMNS} FROM training_models m"  # noqa: S608  # nosec B608 - columnas fijas
        " JOIN training_datasets d ON d.id = m.dataset_id WHERE m.id = ? OR m.name = ?",
        (ref, ref),
    ).fetchone()
    if row is None:
        raise DatasetNotFoundError(f"modelo {ref}")
    item = dict(row)
    item["evaluation"] = json.loads(item.pop("evaluation_json"))
    return item


def _transition(
    db: sqlite3.Connection,
    model: dict[str, Any],
    status: str,
    *,
    user_id: str | None,
    extra_sql: str = "",
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    db.execute(
        f"UPDATE training_models SET status = ?{extra_sql} WHERE id = ?",  # noqa: S608  # nosec B608
        (status, model["id"]),
    )
    record_event(
        db,
        f"training.model.{status}",
        "success",
        actor_user_id=user_id,
        target_type="training_model",
        target_id=model["id"],
        details={"name": model["name"], "from": model["status"], **(details or {})},
    )
    return model | {"status": status}


def register(db: sqlite3.Connection, *, root: Path, job: str, user_id: str) -> dict[str, Any]:
    """Registra el adaptador GGUF de un trabajo terminado con éxito."""
    row: sqlite3.Row | None = db.execute(
        "SELECT j.id, j.status, j.metrics_json, j.base_model_id, v.version, d.id AS dataset_id,"
        " d.name FROM training_jobs j"
        " JOIN training_dataset_versions v ON v.id = j.dataset_version_id"
        " JOIN training_datasets d ON d.id = v.dataset_id WHERE j.id = ?",
        (job,),
    ).fetchone()
    if row is None:
        raise DatasetNotFoundError(f"trabajo {job}")
    if row["status"] != "succeeded":
        raise DatasetError(f"El trabajo no ha terminado con éxito ({row['status']})")
    if db.execute("SELECT 1 FROM training_models WHERE job_id = ?", (job,)).fetchone():
        raise DatasetError("Ese trabajo ya está registrado")
    gguf = json.loads(row["metrics_json"]).get("gguf")
    if not gguf:
        raise DatasetError(
            "El trabajo no tiene adaptador GGUF: repite la exportación"
            " (docker compose --profile training run --rm trainer export <id>)"
        )
    relative = f"jobs/{job}/{gguf['file']}"
    path = root / relative
    if not path.is_file() or _file_sha256(path) != gguf["sha256"]:
        raise DatasetError("El adaptador GGUF falta o no coincide con su SHA-256")
    base = next(e for e in load_catalog()["base_models"] if e["id"] == row["base_model_id"])
    if not base.get("ollama"):
        raise DatasetError(
            f"El modelo base {base['id']} no tiene etiqueta de Ollama en el catálogo"
        )
    model_id = str(uuid.uuid4())
    name = f"{NAMESPACE}/{_slug(row['name'])}:v{row['version']}-{job[:8]}"
    db.execute(
        "INSERT INTO training_models (id, job_id, dataset_id, name, base_model_id, base_ollama,"
        " gguf_path, gguf_sha256, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            model_id,
            job,
            row["dataset_id"],
            name,
            base["id"],
            base["ollama"],
            relative,
            gguf["sha256"],
            user_id,
        ),
    )
    record_event(
        db,
        "training.model.registered",
        "success",
        actor_user_id=user_id,
        target_type="training_model",
        target_id=model_id,
        details={"name": name, "job": job, "base": base["ollama"]},
    )
    return _model(db, model_id)


def publish(
    db: sqlite3.Connection, *, root: Path, ollama: Ollama, model: str, user_id: str
) -> dict[str, Any]:
    """Sube el adaptador a Ollama y crea el modelo sobre el base. Aún no lo usa nadie."""
    item = _model(db, model)
    if item["status"] != "registered":
        raise DatasetError(f"Solo se publica un modelo registrado (está «{item['status']}»)")
    if not ollama.has_model(item["base_ollama"]):
        raise DatasetError(
            f"Ollama no tiene el modelo base {item['base_ollama']}: instálalo en Administración"
        )
    path = root / item["gguf_path"]
    if not path.is_file() or _file_sha256(path) != item["gguf_sha256"]:
        raise DatasetError("El adaptador GGUF falta o no coincide con su SHA-256")
    digest = ollama.push_blob(path, item["gguf_sha256"])
    ollama.create(item["name"], item["base_ollama"], digest)
    return _transition(
        db, item, "published", user_id=user_id, extra_sql=", published_at = CURRENT_TIMESTAMP"
    )


def _pass_rate(results: list[dict[str, Any]], model: str) -> dict[str, bool]:
    """Casos aprobados por un modelo en un JSON de `quality_eval.py --save-answers`."""
    return {
        r["case_id"]: r.get("error") is None and all(c["passed"] for c in r.get("checks") or [])
        for r in results
        if r.get("model") == model
    }


def evaluate(
    db: sqlite3.Connection,
    *,
    model: str,
    answers: Path,
    user_id: str,
    tolerance: int = 0,
) -> dict[str, Any]:
    """Puerta de aprobación (ADR-TRAIN-005 D3), con dos condiciones:

    1. Pérdida en test del adaptador menor que la del base (la mide el trainer).
    2. Sin regresión en quality_eval: el candidato aprueba al menos tantos casos como el base
       (menos `tolerance`) sobre los mismos casos. Se evalúan los dos modelos de Ollama en la misma
       ejecución: python scripts/quality_eval.py --models <base>,<candidato> --save-answers …
    """
    item = _model(db, model)
    if item["status"] not in ("published", "approved"):
        raise DatasetError(f"Solo se evalúa un modelo publicado (está «{item['status']}»)")
    try:
        results = json.loads(answers.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetError(f"No se puede leer {answers}: {exc}") from None
    if not isinstance(results, list):
        raise DatasetError("El fichero no es una salida de quality_eval.py --save-answers")
    base = _pass_rate(results, item["base_ollama"])
    candidate = _pass_rate(results, item["name"])
    cases = sorted(set(base) & set(candidate))
    if not cases:
        raise DatasetError(
            f"El fichero no tiene casos comunes de {item['base_ollama']} y {item['name']}"
        )
    base_pass = sum(base[c] for c in cases)
    candidate_pass = sum(candidate[c] for c in cases)
    metrics_row = db.execute(
        "SELECT metrics_json FROM training_jobs WHERE id = ?", (item["job_id"],)
    ).fetchone()
    metrics = json.loads(metrics_row[0])
    test_loss, base_loss = metrics.get("test_loss"), metrics.get("base_test_loss")
    loss_ok = test_loss is not None and base_loss is not None and test_loss < base_loss
    quality_ok = candidate_pass >= base_pass - tolerance
    evaluation = {
        "passed": loss_ok and quality_ok,
        "loss": {"adapter": test_loss, "base": base_loss, "improved": loss_ok},
        "quality": {
            "cases": len(cases),
            "base_passed": base_pass,
            "candidate_passed": candidate_pass,
            "tolerance": tolerance,
            "ok": quality_ok,
            "regressions": [c for c in cases if base[c] and not candidate[c]],
        },
    }
    db.execute(
        "UPDATE training_models SET evaluation_json = ? WHERE id = ?",
        (json.dumps(evaluation), item["id"]),
    )
    record_event(
        db,
        "training.model.evaluated",
        "success" if evaluation["passed"] else "failure",
        actor_user_id=user_id,
        target_type="training_model",
        target_id=item["id"],
        details={"name": item["name"], "passed": evaluation["passed"]},
    )
    return item | {"evaluation": evaluation}


def approve(db: sqlite3.Connection, *, model: str, user_id: str) -> dict[str, Any]:
    item = _model(db, model)
    if item["status"] != "published":
        raise DatasetError(f"Solo se aprueba un modelo publicado (está «{item['status']}»)")
    if not item["evaluation"].get("passed"):
        raise DatasetError("La evaluación no está hecha o no ha pasado la puerta")
    return _transition(db, item, "approved", user_id=user_id)


def reject(db: sqlite3.Connection, *, ollama: Ollama, model: str, user_id: str) -> dict[str, Any]:
    item = _model(db, model)
    if item["status"] not in ("registered", "published"):
        raise DatasetError(f"Solo se rechaza un modelo sin aprobar (está «{item['status']}»)")
    if item["status"] == "published":
        ollama.delete(item["name"])
    return _transition(db, item, "rejected", user_id=user_id)


def activate(db: sqlite3.Connection, *, model: str, user_id: str) -> dict[str, Any]:
    """Activa un modelo aprobado; el activo anterior del mismo dataset vuelve a `approved`."""
    item = _model(db, model)
    if item["status"] != "approved":
        raise DatasetError(f"Solo se activa un modelo aprobado (está «{item['status']}»)")
    previous: sqlite3.Row | None = db.execute(
        "SELECT id FROM training_models WHERE dataset_id = ? AND status = 'active'",
        (item["dataset_id"],),
    ).fetchone()
    if previous is not None:
        _transition(db, _model(db, previous["id"]), "approved", user_id=user_id)
    return _transition(
        db,
        item,
        "active",
        user_id=user_id,
        extra_sql=", activated_at = CURRENT_TIMESTAMP",
        details={"replaces": previous["id"] if previous else None},
    )


def rollback(
    db: sqlite3.Connection, *, ollama: Ollama, dataset: str, user_id: str
) -> dict[str, Any]:
    """Retira el modelo activo del dataset y reactiva el último que estuvo activo antes."""
    current: sqlite3.Row | None = db.execute(
        "SELECT m.id FROM training_models m JOIN training_datasets d ON d.id = m.dataset_id"
        " WHERE (d.id = ? OR d.name = ?) AND m.status = 'active'",
        (dataset, dataset),
    ).fetchone()
    if current is None:
        raise DatasetError(f"El dataset «{dataset}» no tiene modelo activo")
    retired = retire(db, ollama=ollama, model=current["id"], user_id=user_id)
    previous: sqlite3.Row | None = db.execute(
        "SELECT id FROM training_models WHERE dataset_id = ? AND status = 'approved'"
        " AND activated_at IS NOT NULL ORDER BY activated_at DESC, created_at DESC LIMIT 1",
        (retired["dataset_id"],),
    ).fetchone()
    restored = activate(db, model=previous["id"], user_id=user_id) if previous else None
    return {"retired": retired["name"], "active": restored["name"] if restored else None}


def retire(db: sqlite3.Connection, *, ollama: Ollama, model: str, user_id: str) -> dict[str, Any]:
    """Saca el modelo de Ollama y lo marca retirado. El adaptador se conserva en el volumen."""
    item = _model(db, model)
    if item["status"] in ("retired", "rejected"):
        raise DatasetError(f"El modelo ya está «{item['status']}»")
    if item["status"] != "registered":
        ollama.delete(item["name"])
    return _transition(db, item, "retired", user_id=user_id)


def list_models(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM training_models m"  # noqa: S608  # nosec B608 - columnas fijas
        " JOIN training_datasets d ON d.id = m.dataset_id ORDER BY m.created_at DESC"
    ).fetchall()
    models = []
    for row in rows:
        item = dict(row)
        item["evaluation"] = json.loads(item.pop("evaluation_json"))
        models.append(item)
    return models


def history(db: sqlite3.Connection, model: str) -> list[dict[str, Any]]:
    item = _model(db, model)
    rows = db.execute(
        "SELECT occurred_at, actor_user_id, action, outcome, details FROM audit_events"
        " WHERE target_type = 'training_model' AND target_id = ? ORDER BY id",
        (item["id"],),
    ).fetchall()
    return [dict(r) | {"details": json.loads(r["details"] or "{}")} for r in rows]
