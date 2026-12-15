"""Planificación segura de entrenamientos; no ejecuta código ML en el backend."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from nexaro_training.catalog import sync_catalog
from nexaro_training.datasets import DatasetError

CPU_LORA_MODELS = frozenset({"qwen2.5-1.5b-instruct"})
MAX_CPU_STEPS = 200
MAX_CPU_RANK = 16


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class TrainingPlan:
    run_id: str
    dataset_version_id: str
    dataset_sha256: str
    train_file: str
    validation_file: str
    base_model_id: str
    base_model_license: str
    method: str
    device: str
    max_steps: int
    rank: int
    alpha: int
    output_dir: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def build_cpu_lora_plan(
    db: sqlite3.Connection,
    *,
    dataset_version_id: str,
    base_model_id: str,
    training_root: Path,
    output_root: Path,
    max_steps: int = 100,
    rank: int = 8,
    alpha: int = 16,
) -> TrainingPlan:
    """Valida licencias, estado y ficheros y devuelve un plan reproducible sin iniciar el job."""
    if base_model_id not in CPU_LORA_MODELS:
        raise DatasetError(
            "El perfil CPU inicial solo admite qwen2.5-1.5b-instruct; "
            "los modelos originales no se modifican"
        )
    if not 1 <= max_steps <= MAX_CPU_STEPS:
        raise DatasetError(f"max_steps debe estar entre 1 y {MAX_CPU_STEPS}")
    if not 1 <= rank <= MAX_CPU_RANK:
        raise DatasetError(f"rank debe estar entre 1 y {MAX_CPU_RANK}")
    if alpha < 1 or alpha > 64:
        raise DatasetError("alpha debe estar entre 1 y 64")

    sync_catalog(db)
    model = db.execute(
        "SELECT id, license, commercial_use, intended_use, status FROM training_sources "
        "WHERE id = ? AND kind = 'base_model'",
        (base_model_id,),
    ).fetchone()
    if model is None or model["status"] != "approved":
        raise DatasetError("El modelo base no existe o no está aprobado en el catálogo")
    if model["commercial_use"] not in {"yes", "yes_with_conditions"}:
        raise DatasetError("La licencia del modelo base no permite uso comercial")
    if model["intended_use"] != "base_model":
        raise DatasetError("La entrada del catálogo no es un modelo base")

    version = db.execute(
        "SELECT id, source_id, sha256, status, storage_path "
        "FROM training_dataset_versions WHERE id = ?",
        (dataset_version_id,),
    ).fetchone()
    if version is None:
        raise DatasetError(f"No existe la versión {dataset_version_id}")
    if version["status"] != "approved":
        raise DatasetError(
            f"La versión debe estar approved; estado actual: {version['status']}"
        )
    source = db.execute(
        "SELECT status, commercial_use, intended_use FROM training_sources WHERE id = ?",
        (version["source_id"],),
    ).fetchone()
    if source is None or source["status"] != "approved":
        raise DatasetError("La fuente del dataset no está aprobada")
    if (
        source["commercial_use"] not in {"yes", "yes_with_conditions"}
        or source["intended_use"] != "training"
    ):
        raise DatasetError("La fuente del dataset no está autorizada para entrenamiento comercial")

    root = training_root.resolve()
    data_file = (root / str(version["storage_path"])).resolve()
    if root not in data_file.parents or not data_file.is_file():
        raise DatasetError(
            "No se encuentra el fichero de datos dentro del volumen de entrenamiento"
        )
    stem = data_file.name[:-6] if data_file.name.endswith(".jsonl") else data_file.stem
    train_file = data_file.with_name(stem + ".train.jsonl").resolve()
    validation_file = data_file.with_name(stem + ".validation.jsonl").resolve()
    manifest_file = data_file.with_name(stem + ".manifest.json")
    if (
        root not in train_file.parents
        or root not in validation_file.parents
        or not train_file.is_file()
        or not validation_file.is_file()
        or not manifest_file.is_file()
    ):
        raise DatasetError("Faltan los splits o el manifiesto de la versión")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise DatasetError("El manifiesto del dataset no se puede leer") from None
    if not isinstance(manifest, dict):
        raise DatasetError("El manifiesto del dataset tiene un formato no válido")
    if (
        manifest.get("sha256") != version["sha256"]
        or manifest.get("status") != "draft"
        or _sha256_file(data_file) != version["sha256"]
    ):
        raise DatasetError("El manifiesto o el fichero original no coincide con la versión aprobada")
    split_data = manifest.get("splits")
    if not isinstance(split_data, dict):
        raise DatasetError("El manifiesto no contiene información de splits")
    split_paths = split_data.get("paths")
    split_hashes = split_data.get("sha256")
    if not isinstance(split_paths, dict) or not isinstance(split_hashes, dict):
        raise DatasetError("El manifiesto no contiene rutas y hashes válidos para los splits")
    expected_paths = {
        "train": train_file.relative_to(root).as_posix(),
        "validation": validation_file.relative_to(root).as_posix(),
    }
    for name, path in (("train", train_file), ("validation", validation_file)):
        if (
            split_paths.get(name) != expected_paths[name]
            or split_hashes.get(name) != _sha256_file(path)
        ):
            raise DatasetError(f"El split {name} no coincide con el manifiesto")
    quarantined = manifest.get("quarantined")
    if not isinstance(quarantined, int) or quarantined != 0:
        raise DatasetError("El dataset contiene registros en cuarentena o el recuento no es válido")

    config = {
        "dataset_version_id": dataset_version_id,
        "dataset_sha256": version["sha256"],
        "base_model_id": base_model_id,
        "base_model_license": model["license"],
        "method": "lora",
        "device": "cpu",
        "max_steps": max_steps,
        "rank": rank,
        "alpha": alpha,
    }
    run_id = hashlib.sha256(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:20]
    destination = output_root.resolve() / run_id
    return TrainingPlan(
        run_id=run_id,
        dataset_version_id=dataset_version_id,
        dataset_sha256=str(version["sha256"]),
        train_file=str(train_file),
        validation_file=str(validation_file),
        base_model_id=base_model_id,
        base_model_license=str(model["license"]),
        method="lora",
        device="cpu",
        max_steps=max_steps,
        rank=rank,
        alpha=alpha,
        output_dir=str(destination),
    )
