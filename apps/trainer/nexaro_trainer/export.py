"""Exportación del adaptador LoRA a GGUF (ADR-TRAIN-005) para publicarlo en Ollama como ADAPTER
sobre el modelo base que ya está instalado: unos MB por versión en lugar de ~1 GB por un modelo
fusionado.

Usa `convert_lora_to_gguf.py` de llama.cpp, fijado a una release en Dockerfile.trainer
(LLAMA_CPP_DIR). Se ejecuta como proceso aparte con tiempo límite: si falla, el adaptador en
safetensors se conserva y la exportación se puede repetir con `python -m nexaro_trainer export`.
"""

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

GGUF_NAME = "adapter.gguf"
TIMEOUT_S = 1800


def converter() -> Path:
    return Path(os.environ.get("LLAMA_CPP_DIR", "/opt/llama.cpp")) / "convert_lora_to_gguf.py"


def export_gguf(
    adapter_dir: Path,
    base_dir: Path,
    out_file: Path,
    *,
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Convierte `adapter_dir` (peft) en `out_file`. Devuelve nombre, SHA-256 y tamaño."""
    script = converter()
    if not script.is_file():
        raise FileNotFoundError(f"No está el conversor de llama.cpp en {script}")
    tmp = out_file.with_name(f".{out_file.name}.tmp")
    command = [
        sys.executable,
        str(script),
        "--base",
        str(base_dir),
        "--outfile",
        str(tmp),
        "--outtype",
        "f16",
        str(adapter_dir),
    ]
    proc = run(command, capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    if proc.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        tail = " | ".join((proc.stderr or proc.stdout or "").strip().splitlines()[-3:])
        raise RuntimeError(f"La conversión a GGUF falló ({proc.returncode}): {tail}"[:1500])
    os.replace(tmp, out_file)
    digest = hashlib.sha256()
    with out_file.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    size = out_file.stat().st_size
    return {"file": out_file.name, "sha256": digest.hexdigest(), "size_bytes": size}
