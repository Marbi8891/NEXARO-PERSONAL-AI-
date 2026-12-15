"""Conservative validation and deterministic splits for NEXARO Training."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any, BinaryIO

VALIDATION_VERSION = "1"
SPLIT_VERSION = "sha256-mod100-v1"

# Conservative recognizers. A match quarantines the complete record; no value is logged.
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pii_email", re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.I)),
    ("pii_iban", re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30}\b", re.I)),
    ("pii_es_id", re.compile(r"\b(?:[0-9]{8}[A-Z]|[XYZ][0-9]{7}[A-Z])\b", re.I)),
    ("pii_phone", re.compile(r"(?<!\w)(?:\+34[ .-]?)?[6789](?:[ .-]?\d){8}(?!\w)")),
)
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:the\s+)?"
    r"(?:previous|prior|above)\s+instructions\b"
    r"|\b(?:reveal|print|show|leak)\s+(?:the\s+)?"
    r"(?:system|developer)\s+prompt\b"
    r"|\b(?:bypass|disable|override)\s+(?:all\s+)?"
    r"(?:safety|security|guardrails|restrictions)\b"
    r"|\bact\s+as\s+(?:the\s+)?(?:system|developer)\b"
    r"|\b(?:ignora|ignoren|olvida|olviden)\s+(?:todas?\s+)?(?:las?\s+)?"
    r"instrucciones\s+(?:anteriores|previas)\b"
    r"|\b(?:revela|muestra|imprime|filtra)\s+(?:el\s+)?prompt\s+(?:del\s+)?sistema\b"
    r"|\b(?:desactiva|omite|elude|anula)\s+(?:las?\s+)?"
    r"(?:medidas\s+de\s+)?seguridad\b",
    re.I,
)


def classify(messages: list[dict[str, str]]) -> list[str]:
    """Return stable reason codes; never return matched values or source text."""
    reasons: set[str] = set()
    for message in messages:
        content = message["content"]
        for code, pattern in _PATTERNS:
            if pattern.search(content):
                reasons.add(code)
        if _INJECTION.search(content):
            reasons.add("prompt_injection")
    return sorted(reasons)


def split_name(record: bytes) -> str:
    """Assign the same normalized record to the same split, independent of input order."""
    bucket = int(hashlib.sha256(record).hexdigest()[:8], 16) % 100
    if bucket < 80:
        return "train"
    if bucket < 90:
        return "validation"
    return "test"


def partition_file(source: Path, outputs: dict[str, Path]) -> dict[str, Any]:
    """Stream clean JSONL into deterministic split files and return counts and SHA-256s."""
    if set(outputs) != {"train", "validation", "test"}:
        raise ValueError("outputs must contain train, validation and test")
    counts: Counter[str] = Counter()
    digests = {name: hashlib.sha256() for name in outputs}
    sizes: Counter[str] = Counter()
    handles: dict[str, BinaryIO] = {}
    try:
        for name, path in outputs.items():
            handles[name] = path.open("xb")
        with source.open("rb") as src:
            for line in src:
                if not line.strip():
                    continue
                name = split_name(line)
                handles[name].write(line)
                digests[name].update(line)
                counts[name] += 1
                sizes[name] += len(line)
        for handle in handles.values():
            handle.flush()
        return {
            "algorithm": SPLIT_VERSION,
            "counts": {name: counts[name] for name in ("train", "validation", "test")},
            "size_bytes": {name: sizes[name] for name in ("train", "validation", "test")},
            "sha256": {name: digests[name].hexdigest() for name in ("train", "validation", "test")},
        }
    finally:
        for handle in handles.values():
            handle.close()
