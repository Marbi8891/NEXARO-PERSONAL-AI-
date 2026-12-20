"""Trabajos de entrenamiento: lado del backend (ADR-TRAIN-004, incremento 5).

Encolar no entrena nada (nunca se entrena dentro del backend): valida, registra el trabajo
`queued` y publica `job.json` en el volumen de entrenamiento. El servicio `trainer` se lanza a
demanda, ejecuta los trabajos pendientes y deja `status.json`; `sync_jobs` lo vuelca en la base.
"""

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nexaro_core.audit.service import record_event
from nexaro_training import protocol
from nexaro_training.catalog import sync_catalog
from nexaro_training.datasets import DatasetError, DatasetNotFoundError

_COLUMNS = (
    "j.id, j.status, j.base_model_id, j.params_json, j.metrics_json, j.error, j.output_path,"
    " j.created_at, j.started_at, j.finished_at, v.version, d.name AS dataset"
)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def create_job(
    db: sqlite3.Connection,
    *,
    root: Path,
    dataset: str,
    version: int,
    base_model: str,
    overrides: dict[str, Any] | None,
    user_id: str,
) -> dict[str, Any]:
    """Encola un trabajo sobre una versión APROBADA y un modelo base aprobado del catálogo."""
    try:
        params = protocol.params(overrides)
    except protocol.ProtocolError as exc:
        raise DatasetError(str(exc)) from None
    row: sqlite3.Row | None = db.execute(
        "SELECT v.id, v.status, v.storage_path, v.sha256, v.train_records, d.id AS dataset_id,"
        " d.name FROM training_dataset_versions v JOIN training_datasets d ON d.id = v.dataset_id"
        " WHERE (d.id = ? OR d.name = ?) AND v.version = ?",
        (dataset, dataset, version),
    ).fetchone()
    if row is None:
        raise DatasetNotFoundError(f"{dataset} v{version}")
    if row["status"] != "approved":
        raise DatasetError(f"La versión {version} no está aprobada ({row['status']})")
    sync_catalog(db)
    model: sqlite3.Row | None = db.execute(
        "SELECT id, kind, status, license FROM training_sources WHERE id = ?", (base_model,)
    ).fetchone()
    if model is None or model["kind"] != "base_model":
        raise DatasetError(f"«{base_model}» no es un modelo base del catálogo")
    if model["status"] != "approved":
        raise DatasetError(f"El modelo base «{base_model}» no está aprobado ({model['status']})")
    # El fichero es inmutable: si no coincide con su hash, algo lo ha tocado fuera de NEXARO.
    data_file = root / row["storage_path"]
    if not data_file.is_file() or _file_sha256(data_file) != row["sha256"]:
        raise DatasetError("El fichero de la versión falta o no coincide con su SHA-256")

    job_id = str(uuid.uuid4())
    folder = protocol.job_dir(root, job_id)
    spec = {
        "format": protocol.JOB_FORMAT,
        "id": job_id,
        "dataset": {
            "id": row["dataset_id"],
            "name": row["name"],
            "version": version,
            "storage_path": row["storage_path"],
            "sha256": row["sha256"],
            "train_records": row["train_records"],
        },
        "base_model": {"id": model["id"], "license": model["license"]},
        "params": params,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    db.execute(
        "INSERT INTO training_jobs (id, dataset_version_id, base_model_id, params_json, created_by)"
        " VALUES (?, ?, ?, ?, ?)",
        (job_id, row["id"], model["id"], json.dumps(params), user_id),
    )
    record_event(
        db,
        "training.job.create",
        "success",
        actor_user_id=user_id,
        target_type="training_job",
        target_id=job_id,
        details={"dataset": row["name"], "version": version, "base_model": model["id"]},
    )
    # Se publica el último paso: si falla, la transacción se revierte y no queda trabajo huérfano.
    folder.mkdir(parents=True)
    protocol.write_json(folder / "job.json", spec)
    return spec | {"status": "queued"}


def sync_jobs(db: sqlite3.Connection, root: Path) -> int:
    """Vuelca en la base el `status.json` de los trabajos sin terminar. Devuelve cuántos cambian."""
    pending = db.execute(
        "SELECT id, status FROM training_jobs WHERE status IN ('queued', 'running')"
    ).fetchall()
    changed = 0
    for job in pending:
        try:
            status = protocol.read_json(protocol.job_dir(root, job["id"]) / "status.json")
        except (protocol.ProtocolError, json.JSONDecodeError):
            status = {"status": "failed", "error": "status.json ilegible"}
        if not status or status.get("status") not in protocol.STATUSES:
            continue
        new = status["status"]
        if new == job["status"] and new != "running":
            continue
        db.execute(
            "UPDATE training_jobs SET status = ?, metrics_json = ?, error = ?, output_path = ?,"
            " started_at = COALESCE(?, started_at), finished_at = ? WHERE id = ?",
            (
                new,
                json.dumps(status.get("metrics") or {}),
                (str(status["error"])[:2000] if status.get("error") else None),
                status.get("output_path"),
                status.get("started_at"),
                status.get("finished_at"),
                job["id"],
            ),
        )
        if new != job["status"]:
            changed += 1
            if new in ("succeeded", "failed"):
                record_event(
                    db,
                    f"training.job.{new}",
                    "success" if new == "succeeded" else "failure",
                    target_type="training_job",
                    target_id=job["id"],
                )
    return changed


def list_jobs(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM training_jobs j"  # noqa: S608  # nosec B608 - columnas fijas
        " JOIN training_dataset_versions v ON v.id = j.dataset_version_id"
        " JOIN training_datasets d ON d.id = v.dataset_id ORDER BY j.created_at DESC"
    ).fetchall()
    jobs = []
    for row in rows:
        item = dict(row)
        item["params"] = json.loads(item.pop("params_json"))
        item["metrics"] = json.loads(item.pop("metrics_json"))
        jobs.append(item)
    return jobs
