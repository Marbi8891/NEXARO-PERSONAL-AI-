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
ExportFn = Callable[[Path, Path, Path], dict[str, Any]]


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


def _export(folder: Path, base_dir: Path, export: ExportFn | None) -> dict[str, Any]:
    """Exporta el adaptador a GGUF. Un fallo NO tumba el trabajo: el adaptador ya entrenado se
    conserva y la exportación se puede repetir (python -m nexaro_trainer export <id>)."""
    if export is None:
        return {}
    try:
        return {"gguf": export(folder / "adapter", base_dir, folder / "adapter.gguf")}
    except Exception as exc:  # cualquier fallo queda anotado; el entrenamiento ya está hecho
        print(traceback.format_exc(), flush=True)
        return {"gguf_error": f"{type(exc).__name__}: {exc}"[:1500]}


def export_job(folder: Path, *, models_root: Path, export: ExportFn) -> dict[str, Any]:
    """Repite la exportación de un trabajo terminado y actualiza su `status.json`."""
    status = protocol.read_json(folder / "status.json") or {}
    if status.get("status") != "succeeded":
        raise protocol.ProtocolError("Solo se exporta un trabajo terminado con éxito")
    spec = protocol.read_json(folder / "job.json") or {}
    metrics = {
        k: v for k, v in (status.get("metrics") or {}).items() if k not in ("gguf", "gguf_error")
    }
    metrics |= _export(folder, models_root / spec["base_model"]["id"], export)
    status["metrics"] = metrics
    protocol.write_json(folder / "status.json", status)
    return status


def run_job(
    folder: Path,
    *,
    root: Path,
    models_root: Path,
    train: TrainFn,
    export: ExportFn | None = None,
) -> dict[str, Any]:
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

        base_dir = models_root / spec["base_model"]["id"]
        metrics = train(
            spec=spec,
            params=params,
            data_root=root,
            base_dir=base_dir,
            out_dir=output,
            progress=progress,
        )
        metrics |= _export(folder, base_dir, export)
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


def run(
    root: Path,
    models_root: Path,
    *,
    train: TrainFn,
    run_all: bool,
    export: ExportFn | None = None,
) -> list[dict[str, Any]]:
    """Ejecuta el trabajo pendiente más antiguo (o todos, con run_all). Devuelve sus estados."""
    results = []
    for folder in pending(root):
        if not _claim(folder):
            continue
        print(f"trabajo {folder.name}: entrenando", flush=True)
        result = run_job(folder, root=root, models_root=models_root, train=train, export=export)
        print(f"trabajo {folder.name}: {result['status']}", flush=True)
        results.append(result)
        if not run_all:
            break
    return results
