"""Ejecuta los trabajos pendientes del volumen de entrenamiento (ADR-TRAIN-004).

Sin dependencias de ML: la función que entrena se inyecta (`lora.train` en producción), así que el
ciclo de vida (tomar, comprobar, registrar estado, limpiar) se prueba sin torch.

Un trabajo se toma creando `claim` con O_EXCL: dos trainers a la vez nunca ejecutan el mismo.
"""

import hashlib
import os
import shutil
import traceback
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nexaro_training import protocol

TrainFn = Callable[..., dict[str, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def pending(root: Path) -> list[Path]:
    """Carpetas de trabajo con `job.json` y sin tomar, de la más antigua a la más reciente."""
    jobs = root / protocol.JOBS_DIR
    if not jobs.is_dir():
        return []
    found = [d for d in jobs.iterdir() if (d / "job.json").is_file() and not (d / "claim").exists()]
    return sorted(found, key=lambda d: (d / "job.json").stat().st_mtime)


def _claim(folder: Path) -> bool:
    try:
        fd = os.open(folder / "claim", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w") as handle:
        handle.write(f"{os.getpid()} {_now()}\n")
    return True


def run_job(folder: Path, *, root: Path, models_root: Path, train: TrainFn) -> dict[str, Any]:
    """Ejecuta un trabajo ya tomado y deja su `status.json` final. Nunca lanza excepciones."""
    status: dict[str, Any] = {"status": "running", "started_at": _now()}
    protocol.write_json(folder / "status.json", status)
    output = folder / "adapter"
    try:
        spec = protocol.read_json(folder / "job.json") or {}
        if spec.get("format") != protocol.JOB_FORMAT:
            raise protocol.ProtocolError(f"Formato de trabajo no admitido: {spec.get('format')}")
        dataset = spec["dataset"]
        data_file = root / dataset["storage_path"]
        if not data_file.is_file() or _sha256(data_file) != dataset["sha256"]:
            raise protocol.ProtocolError("El dataset falta o no coincide con su SHA-256")
        params = protocol.params(spec["params"])

        def progress(metrics: dict[str, Any]) -> None:
            protocol.write_json(folder / "status.json", status | {"metrics": metrics})

        metrics = train(
            spec=spec,
            params=params,
            data_root=root,
            base_dir=models_root / spec["base_model"]["id"],
            out_dir=output,
            progress=progress,
        )
        status |= {
            "status": "succeeded",
            "metrics": metrics,
            "output_path": str(output.relative_to(root)),
        }
    except Exception as exc:  # cualquier fallo debe quedar en status.json
        shutil.rmtree(output, ignore_errors=True)  # nada de adaptadores a medias
        print(traceback.format_exc(), flush=True)
        status |= {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:2000]}
    shutil.rmtree(folder / "work", ignore_errors=True)  # directorio de trabajo de transformers
    status["finished_at"] = _now()
    protocol.write_json(folder / "status.json", status)
    return status


def run(root: Path, models_root: Path, *, train: TrainFn, run_all: bool) -> list[dict[str, Any]]:
    """Ejecuta el trabajo pendiente más antiguo (o todos, con run_all). Devuelve sus estados."""
    results = []
    for folder in pending(root):
        if not _claim(folder):
            continue
        print(f"trabajo {folder.name}: entrenando", flush=True)
        result = run_job(folder, root=root, models_root=models_root, train=train)
        print(f"trabajo {folder.name}: {result['status']}", flush=True)
        results.append(result)
        if not run_all:
            break
    return results
