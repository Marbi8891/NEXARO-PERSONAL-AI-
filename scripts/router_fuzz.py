"""Fuzz diferencial Python/Rust de la clasificación de NEXARO Router (ADR-0049).

Genera mensajes con términos de las señales, variantes de mayúsculas, acentos compuestos y
descompuestos, signos y caracteres Unicode, y compara Python con el ejemplo Rust
`classify_stdin`. Sale con 1 si alguna clasificación difiere.

    cargo build -q -p nexaro-router --example classify_stdin
    python scripts/router_fuzz.py --cases 5000 --seed 7
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ai_gateway.router import RULES, classify  # noqa: E402

BINARY = ROOT / "target" / "debug" / "examples" / "classify_stdin"
# Signos y caracteres Unicode delicados: espacio duro, ZWJ, acento combinante, ß, İ turca,
# letra en mayúscula de título, dígito árabe y superíndice.
NOISE = [
    *" ,.;:¿?¡!()[]{}\"'-_/\\\n\t`*#+",
    *map(chr, (0xA0, 0x200D, 0x301, 0xDF, 0x130, 0x1C5, 0x661, 0xB2)),
]
FILLER = ["el", "de", "la", "que", "este", "with", "the", "y", "o", "para", "mi"]


def terms() -> list[str]:
    """Palabras sueltas sacadas de los patrones (sin la sintaxis de regex)."""
    found: set[str] = set()
    for signals in RULES["signals"].values():
        for signal in signals:
            for alternative in signal["pattern"].split("|"):
                word = re.sub(r"\(\?:[^)]*\)\??|\[[^\]]*\]|\\[a-z]|[?{}\d,()*+\\]", "", alternative)
                if word.strip():
                    found.add(word.strip())
    return sorted(found)


def mutate(word: str, rng: random.Random) -> str:
    choice = rng.random()
    if choice < 0.2:
        return word.upper()
    if choice < 0.3:
        return unicodedata.normalize("NFD", word)
    if choice < 0.4:
        return word.title()
    if choice < 0.45 and len(word) > 2:
        i = rng.randrange(1, len(word))
        return word[:i] + rng.choice(NOISE) + word[i:]
    return word


def message(words: list[str], rng: random.Random) -> str:
    parts = []
    for _ in range(rng.randint(0, 9)):
        pick = rng.random()
        if pick < 0.5:
            parts.append(mutate(rng.choice(words), rng))
        elif pick < 0.8:
            parts.append(rng.choice(FILLER))
        else:
            parts.append(rng.choice(NOISE))
        parts.append(rng.choice([" ", " ", "", rng.choice(NOISE)]))
    return "".join(parts)


def python_view(text: str) -> dict[str, object]:
    r = classify(text)
    return {
        "task": r.task,
        "confidence": r.confidence,
        "scores": dict(r.scores),
        "secondary": r.secondary,
        "ambiguous": r.ambiguous,
        "guess": r.guess,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    rng = random.Random(args.seed)  # noqa: S311 - reproducible, no criptográfico
    words = terms()
    messages = [message(words, rng) for _ in range(args.cases)]
    run = subprocess.run(  # noqa: S603 - binario propio compilado en este repositorio
        [str(BINARY)],
        input="\n".join(json.dumps(m) for m in messages) + "\n",
        capture_output=True,
        text=True,
        check=True,
    )
    mismatches = 0
    for text, line in zip(messages, run.stdout.splitlines(), strict=True):
        rust = json.loads(line)
        python = python_view(text)
        if rust != python and not (
            {k: v for k, v in rust.items() if k != "confidence"}
            == {k: v for k, v in python.items() if k != "confidence"}
            and abs(rust["confidence"] - python["confidence"]) < 1e-12
        ):
            mismatches += 1
            if mismatches <= 10:
                print(
                    json.dumps(
                        {"message": text, "python": python, "rust": rust}, ensure_ascii=False
                    )
                )
    print(f"{len(messages)} mensajes, {mismatches} diferencias")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
