"""Transiciones explícitas del ciclo de vida de versiones de datasets."""

from __future__ import annotations

import sqlite3
from typing import Any

from nexaro_core.audit.service import record_event
from nexaro_core.database.connection import begin_write
from nexaro_training.datasets import DatasetError

_TRANSITIONS = {
    "draft": {"approved", "rejected"},
    "quarantine": {"rejected"},
    "approved": {"archived"},
    "rejected": set(),
    "archived": set(),
}


def transition_version(
    db: sqlite3.Connection, *, version_id: str, target: str, user_id: str
) -> dict[str, Any]:
    """Cambia el estado de una versión; no permite saltarse cuarentena ni reaprobar rechazadas."""
    if target not in {"approved", "rejected", "archived"}:
        raise DatasetError(f"Estado de destino no permitido: {target}")
    # Reutiliza la transacción del llamador cuando ya existe; BEGIN IMMEDIATE
    # solo es necesario al invocar esta operación fuera de una transacción.
    if not db.in_transaction:
        begin_write(db)
    row = db.execute(
        "SELECT id, dataset_id, version, status, sha256 "
        "FROM training_dataset_versions WHERE id = ?",
        (version_id,),
    ).fetchone()
    if row is None:
        raise DatasetError(f"No existe la versión {version_id}")
    current = str(row["status"])
    if target not in _TRANSITIONS.get(current, set()):
        raise DatasetError(f"Transición no permitida: {current} -> {target}")
    if target == "approved":
        source = db.execute(
            "SELECT s.status, s.commercial_use, s.intended_use FROM training_sources s "
            "JOIN training_dataset_versions v ON v.source_id = s.id WHERE v.id = ?",
            (version_id,),
        ).fetchone()
        if source is None or source["status"] != "approved":
            raise DatasetError("La fuente del dataset ya no está aprobada")
        if source["commercial_use"] not in {"yes", "yes_with_conditions"}:
            raise DatasetError("La licencia de la fuente no permite uso comercial")
        if source["intended_use"] != "training":
            raise DatasetError("La fuente no está autorizada para entrenamiento")
    db.execute(
        "UPDATE training_dataset_versions SET status = ? WHERE id = ? AND status = ?",
        (target, version_id, current),
    )
    record_event(
        db,
        f"training.dataset_version.{target}",
        "success",
        actor_user_id=user_id,
        target_type="training_dataset_version",
        target_id=version_id,
        details={"from": current, "to": target, "version": int(row["version"])},
    )
    return {
        "id": version_id,
        "dataset_id": row["dataset_id"],
        "version": int(row["version"]),
        "status": target,
        "sha256": row["sha256"],
    }
