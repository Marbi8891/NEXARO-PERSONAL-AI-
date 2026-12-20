"""Contrato de ficheros entre el backend y el servicio `trainer` (ADR-TRAIN-004). Solo biblioteca
estándar: lo importan los dos lados.

    <training>/jobs/<id>/job.json      lo escribe el backend al encolar (inmutable)
    <training>/jobs/<id>/claim         lo crea el trainer al tomar el trabajo (O_EXCL)
    <training>/jobs/<id>/status.json   lo escribe el trainer: running → succeeded | failed
    <training>/jobs/<id>/adapter/      adaptador LoRA resultante

El trainer nunca ve la base de datos: el backend sincroniza `status.json` con `training_jobs`.
"""

import json
import os
from pathlib import Path
from typing import Any

JOB_FORMAT = 1
JOBS_DIR = "jobs"
STATUSES = ("queued", "running", "succeeded", "failed")

# Valores para VALIDAR el pipeline en CPU (Qwen2.5 1.5B): un adaptador pequeño y un lote mínimo.
DEFAULT_PARAMS: dict[str, Any] = {
    "epochs": 1,
    "max_steps": 0,  # 0 = sin límite (manda epochs)
    "learning_rate": 2e-4,
    "lora_r": 8,
    "lora_alpha": 16,
    "lora_dropout": 0.05,
    "max_seq_len": 1024,
    "batch_size": 1,
    "grad_accum": 8,
    "seed": 42,
}
_RANGES: dict[str, tuple[float, float]] = {
    "epochs": (1, 20),
    "max_steps": (0, 100_000),
    "learning_rate": (1e-6, 1e-2),
    "lora_r": (1, 128),
    "lora_alpha": (1, 512),
    "lora_dropout": (0.0, 0.5),
    "max_seq_len": (64, 8192),
    "batch_size": (1, 64),
    "grad_accum": (1, 256),
    "seed": (0, 2**31 - 1),
}
_FLOATS = {"learning_rate", "lora_dropout"}


class ProtocolError(ValueError):
    """Mensaje apto para el administrador."""


def params(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parámetros por defecto con los cambios pedidos, validados por tipo y rango."""
    result = dict(DEFAULT_PARAMS)
    for key, value in (overrides or {}).items():
        if key not in DEFAULT_PARAMS:
            raise ProtocolError(f"Parámetro desconocido: {key}")
        if value is None:
            continue
        cast = float if key in _FLOATS else int
        try:
            number = cast(value)
        except (TypeError, ValueError):
            raise ProtocolError(f"{key}: no es un número") from None
        low, high = _RANGES[key]
        if not low <= number <= high:
            raise ProtocolError(f"{key}: fuera de rango ({low} a {high})")
        result[key] = number
    return result


def job_dir(root: Path, job_id: str) -> Path:
    if not job_id.replace("-", "").isalnum():
        raise ProtocolError("Identificador de trabajo no válido")
    return root / JOBS_DIR / job_id


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Escritura atómica: nadie lee nunca un JSON a medias."""
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(data, dict):
        raise ProtocolError(f"{path.name} no es un objeto JSON")
    return data
