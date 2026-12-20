"""Descarga de modelos base (ADR-TRAIN-004). Lo ejecuta el servicio `trainer-fetch`, el ÚNICO del
perfil `training` con red; el `trainer` entrena sin red sobre lo que este deja en /models.

Solo descarga modelos `base_model` APROBADOS en el catálogo (licencia compatible con uso comercial
verificada) y solo los ficheros necesarios para entrenar. Anota la revisión exacta descargada para
que un entrenamiento se pueda repetir.
"""

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from nexaro_training.catalog import entries, load_catalog

ALLOW_PATTERNS = [
    "*.json",
    "*.safetensors",
    "tokenizer*",
    "vocab.*",
    "merges.txt",
    "*.jinja",
    "LICENSE*",
]
MANIFEST = "nexaro-fetch.json"


class FetchError(ValueError):
    pass


def repo_id(base_model: str, catalog: dict[str, Any] | None = None) -> str:
    """Repositorio de Hugging Face de un modelo base aprobado, sacado de su URL del catálogo."""
    entry = next((e for e in entries(catalog or load_catalog()) if e["id"] == base_model), None)
    if entry is None or entry["kind"] != "base_model":
        raise FetchError(f"«{base_model}» no es un modelo base del catálogo")
    if entry["status"] != "approved":
        raise FetchError(f"El modelo base «{base_model}» no está aprobado ({entry['status']})")
    url = urlparse(entry["url"])
    parts = [p for p in url.path.split("/") if p]
    if url.hostname != "huggingface.co" or len(parts) != 2:
        raise FetchError(f"«{base_model}» no apunta a un repositorio de Hugging Face")
    return f"{parts[0]}/{parts[1]}"


def fetch(
    base_model: str,
    models_root: Path,
    *,
    revision: str | None = None,
    download: Callable[..., str] | None = None,
    resolve: Callable[[str, str | None], str] | None = None,
) -> dict[str, Any]:
    """Descarga en models_root/<id>. `download`/`resolve` se inyectan en las pruebas."""
    repo = repo_id(base_model)
    if download is None or resolve is None:
        from huggingface_hub import HfApi, snapshot_download

        download = download or snapshot_download

        def _resolve(name: str, rev: str | None) -> str:
            return str(HfApi().model_info(name, revision=rev).sha)

        resolve = resolve or _resolve
    commit = resolve(repo, revision)  # se fija la revisión exacta antes de descargar
    target = models_root / base_model
    download(repo_id=repo, revision=commit, local_dir=str(target), allow_patterns=ALLOW_PATTERNS)
    files = sorted(p.name for p in target.iterdir() if p.is_file() and p.name != MANIFEST)
    manifest = {
        "base_model": base_model,
        "repo": repo,
        "revision": commit,
        "files": files,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
