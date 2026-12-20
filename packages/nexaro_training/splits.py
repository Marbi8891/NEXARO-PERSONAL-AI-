"""Reparto train/val/test (ADR-TRAIN-003 D3). Solo biblioteca estándar: lo usan el backend y la
imagen del `trainer`, que no lleva el resto de NEXARO.

El conjunto de una línea lo decide su SHA-256, así que un registro cae siempre en el mismo conjunto,
en cualquier versión y en cualquier máquina.
"""

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

SPLITS = ("train", "val", "test")
SPLIT_RULE = "sha256(línea)[:8] mod 100: <80 train, <90 val, resto test"


def split_of(line: bytes) -> str:
    """Conjunto de una línea del JSONL normalizado (con su salto de línea final)."""
    bucket = int.from_bytes(hashlib.sha256(line).digest()[:8], "big") % 100
    return "train" if bucket < 80 else "val" if bucket < 90 else "test"


def iter_split(root: Path, storage_path: str, split: str) -> Iterator[dict[str, Any]]:
    """Registros de un conjunto, leyendo el fichero en streaming."""
    if split not in SPLITS:
        raise ValueError(f"Conjunto desconocido: {split}")
    with (root / storage_path).open("rb") as handle:
        for line in handle:
            if split_of(line) == split:
                record: dict[str, Any] = json.loads(line)
                yield record
