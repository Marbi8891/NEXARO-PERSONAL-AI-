"""Evaluación de la recuperación de documentos (ADR-0058): BM25 frente a búsqueda híbrida con
tus propios documentos y preguntas. Solo local: usa Ollama de OLLAMA_BASE_URL y EMBEDDING_MODEL.

Casos en JSONL, uno por línea (el título exacto del documento que debería salir):

    {"question": "¿Cuánto es la fianza?", "expected": "Contrato de alquiler"}

Uso (en el equipo donde corre NEXARO, con la base de datos y Ollama accesibles):

    EMBEDDING_MODEL=bge-m3 python scripts/eval_retrieval.py --org <id> --cases casos.jsonl --index

`--index` calcula antes los vectores que falten (escribe en la tabla `embeddings`, igual que
«Reindexar» en el Control Center). Sin él no se escribe nada. Criterio de aceptación: híbrida >=
BM25 en recall@k y MRR. Sale con código 1 si no se cumple.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT, ROOT / "packages"):
    sys.path.insert(0, str(extra))

from ai_gateway.providers.ollama.provider import OllamaProvider  # noqa: E402
from nexaro_core.config import Settings  # noqa: E402
from nexaro_core.database import Database  # noqa: E402
from products.personal_ai.knowledge import Knowledge, evaluate  # noqa: E402


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--org", required=True, help="id de la organización")
    parser.add_argument("--cases", required=True, type=Path, help="fichero JSONL de casos")
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--index", action="store_true", help="indexar antes lo que falte")
    args = parser.parse_args()

    settings = Settings()
    if not settings.embedding_model:
        print("EMBEDDING_MODEL está vacío: no hay búsqueda híbrida que evaluar", file=sys.stderr)
        return 2
    if not settings.database_path.is_file():  # no crear una base vacía por un DATABASE_PATH erróneo
        print(f"No existe la base de datos {settings.database_path}", file=sys.stderr)
        return 2
    cases = [
        json.loads(line)
        for line in args.cases.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    provider = OllamaProvider(settings.ollama_base_url, keep_alive=settings.ollama_keep_alive)
    knowledge = Knowledge(
        Database(settings.database_path), provider.embed, settings.embedding_model
    )
    try:
        if args.index:
            print(json.dumps(await knowledge.index(args.org), ensure_ascii=False))
        report = await evaluate(knowledge, args.org, cases, args.k)
    finally:
        await provider.aclose()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    lexical, hybrid = report["lexical"], report["hybrid"]
    passed = hybrid["recall_at_k"] >= lexical["recall_at_k"] and hybrid["mrr"] >= lexical["mrr"]
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
