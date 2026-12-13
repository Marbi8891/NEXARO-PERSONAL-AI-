"""NEXARO Knowledge, fase 2 (ADR-0058): búsqueda híbrida local sobre los documentos.

- Léxica: BM25 de `documents.search` (sin cambios).
- Semántica: coseno entre el vector de la consulta y los de los fragmentos, guardados en la tabla
  `embeddings` (reservada desde la migración 2) y normalizados, así coseno = producto escalar.
- Fusión: Reciprocal Rank Fusion (RRF, k = 60). No mezcla puntuaciones de escalas distintas, solo
  posiciones; no necesita calibración.

Degradación: sin modelo de embeddings configurado, con el proveedor de nube, con Ollama caído o
con fragmentos sin indexar, la búsqueda sigue funcionando y es exactamente la de antes (BM25). La
semántica solo añade.

Rendimiento: la matriz de vectores de cada organización se carga una vez y se guarda en memoria
del proceso; se invalida cuando cambia el número o el último id de sus vectores (una consulta
agregada barata por búsqueda). Peor caso: 100 documentos * 200 fragmentos * 1024 dimensiones *
4 bytes = 80 MB por organización; con numpy, el producto matriz-vector tarda milisegundos.
"""

import asyncio
import logging
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from nexaro_core.database import Database
from products.personal_ai import documents as docs
from products.personal_ai.lexical import LexicalIndex, organization_version

log = logging.getLogger("nexaro.knowledge")

RRF_K = 60
CANDIDATES = 40  # posiciones de cada lista que entran en la fusión
QUERY_TIMEOUT_SECONDS = 15.0  # la consulta no espera más: se responde con BM25
INDEX_TIMEOUT_SECONDS = 180.0  # un lote de fragmentos en CPU puede tardar
INDEX_BATCH = 16
CACHE_ORGANIZATIONS = 8
MIN_SIMILARITY = 0.2  # por debajo, un fragmento «parecido» es ruido y no entra por la vía semántica


class Embedder(Protocol):
    async def __call__(
        self, model: str, texts: list[str], *, timeout: float
    ) -> list[list[float]]: ...


@dataclass(frozen=True)
class Retrieval:
    hits: list[docs.Hit]
    mode: str  # "hybrid" | "lexical"
    reason: str | None = None  # por qué no fue híbrida (para diagnóstico; nunca contenido)


def _normalized(vector: list[float] | np.ndarray) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(array))
    if not np.isfinite(norm) or norm == 0.0:
        raise ValueError("vector vacío o no finito")
    return array / norm


class Knowledge:
    """Índice semántico de documentos. Sin estado global de módulo: una instancia por
    aplicación, con su caché y su cerrojo de indexado."""

    def __init__(self, database: Database, embedder: Embedder | None, model: str) -> None:
        self._database = database
        self._embedder = embedder
        self.model = model.strip()
        # organización → (versión, ids de fragmento, proyecto de cada fragmento, matriz)
        self._cache: OrderedDict[
            str, tuple[tuple[int, int, int], list[str], np.ndarray, np.ndarray]
        ] = OrderedDict()
        self._index_lock = asyncio.Lock()
        self._cache_lock = threading.Lock()  # la búsqueda corre en hilos (asyncio.to_thread)
        # BM25 con índice invertido en memoria (P2.1): mismos resultados que `docs.search`.
        self.lexical = LexicalIndex()

    @property
    def database(self) -> Database:
        return self._database

    @property
    def enabled(self) -> bool:
        return bool(self.model) and self._embedder is not None

    # --- consulta ------------------------------------------------------------------------------

    async def query_vector(self, text: str) -> tuple[np.ndarray | None, str | None]:
        """Vector de la consulta o (None, motivo). Nunca lanza: cualquier fallo es BM25."""
        if not self.enabled or self._embedder is None:
            return None, "disabled"
        try:
            [vector] = await self._embedder(self.model, [text], timeout=QUERY_TIMEOUT_SECONDS)
            return _normalized(vector), None
        except Exception as error:  # proveedor caído, modelo sin instalar, respuesta rara
            log.warning("knowledge.query_embedding_failed", extra={"error": type(error).__name__})
            return None, type(error).__name__

    def _matrix(
        self, db: sqlite3.Connection, organization_id: str
    ) -> tuple[list[str], np.ndarray, np.ndarray] | None:
        # Versión = documentos (creados, borrados) + vectores del modelo. No vale MAX(rowid): SQLite
        # reutiliza los rowid más altos tras un borrado (ver `organization_version`).
        count = db.execute(
            "SELECT COUNT(*) AS n FROM embeddings WHERE organization_id = ? AND model = ?",
            (organization_id, self.model),
        ).fetchone()["n"]
        version = (*organization_version(db, organization_id), int(count))
        with self._cache_lock:
            if count == 0:
                self._cache.pop(organization_id, None)
                return None
            cached = self._cache.get(organization_id)
            if cached is not None and cached[0] == version:
                self._cache.move_to_end(organization_id)
                return cached[1], cached[2], cached[3]
        rows = db.execute(
            """
            SELECT e.chunk_id, e.dimensions, e.vector, d.project_id FROM embeddings e
            JOIN document_chunks c ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
            WHERE e.organization_id = ? AND e.model = ? AND d.deleted_at IS NULL
            ORDER BY e.rowid
            """,
            (organization_id, self.model),
        ).fetchall()
        if not rows:
            return None
        dimensions = rows[0]["dimensions"]
        rows = [r for r in rows if r["dimensions"] == dimensions]  # un cambio de modelo a medias
        ids = [r["chunk_id"] for r in rows]
        owners = np.array([r["project_id"] for r in rows], dtype=object)
        matrix = np.frombuffer(b"".join(r["vector"] for r in rows), dtype=np.float32).reshape(
            len(rows), dimensions
        )
        with self._cache_lock:
            self._cache[organization_id] = (version, ids, owners, matrix)
            self._cache.move_to_end(organization_id)
            while len(self._cache) > CACHE_ORGANIZATIONS:
                self._cache.popitem(last=False)
        return ids, owners, matrix

    def _semantic(
        self,
        db: sqlite3.Connection,
        organization_id: str,
        query: np.ndarray,
        project_id: str | None = None,
    ) -> list[str]:
        loaded = self._matrix(db, organization_id)
        if loaded is None:
            return []
        ids, owners, matrix = loaded
        if matrix.shape[1] != query.shape[0]:
            return []  # vectores de otra dimensión (modelo cambiado sin reindexar)
        scores = matrix @ query
        if project_id is not None:  # ADR-0059: solo fragmentos del proyecto
            scores = np.where(owners == project_id, scores, -np.inf)
        top = min(CANDIDATES, len(ids))
        order = np.argpartition(-scores, top - 1)[:top]
        order = order[np.argsort(-scores[order])]
        return [ids[i] for i in order if scores[i] >= MIN_SIMILARITY]  # -inf nunca pasa

    def search(
        self,
        db: sqlite3.Connection,
        organization_id: str,
        query: str,
        limit: int,
        query_vector: np.ndarray | None,
        reason: str | None = None,
        project_id: str | None = None,
    ) -> Retrieval:
        """Con `project_id`, solo documentos de ese proyecto (ADR-0059) en las dos vías."""
        lexical = self.lexical.search(db, organization_id, query, CANDIDATES, project_id)
        if query_vector is None:
            return Retrieval(lexical[:limit], "lexical", reason)
        semantic = self._semantic(db, organization_id, query_vector, project_id)
        if not semantic:
            return Retrieval(lexical[:limit], "lexical", "no_vectors")

        # Fusión por posiciones. Clave de fragmento: (documento, ordinal).
        chunk_keys: dict[str, tuple[str, int]] = {}
        placeholders = ",".join("?" * len(semantic))
        for row in db.execute(
            f"SELECT c.id, c.document_id, c.ordinal FROM document_chunks c"  # noqa: S608  # nosec B608 - solo «?»
            f" JOIN documents d ON d.id = c.document_id"
            f" WHERE c.organization_id = ? AND d.deleted_at IS NULL AND c.id IN ({placeholders})",
            (organization_id, *semantic),
        ).fetchall():
            chunk_keys[row["id"]] = (row["document_id"], row["ordinal"])

        scores: dict[tuple[str, int], float] = {}
        for rank, hit in enumerate(lexical):
            key = (hit.document_id, hit.ordinal)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, chunk_id in enumerate(c for c in semantic if c in chunk_keys):
            key = chunk_keys[chunk_id]
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank + 1)
        best = sorted(scores, key=lambda k: (-scores[k], k))[:limit]

        known = {(h.document_id, h.ordinal): h for h in lexical}
        missing = [k for k in best if k not in known]
        if missing:
            known.update(_hits_for(db, organization_id, missing))
        hits = [
            docs.Hit(h.document_id, h.title, h.ordinal, h.snippet, round(scores[k], 6), h.content)
            for k in best
            if (h := known.get(k)) is not None
        ]
        return Retrieval(hits, "hybrid")

    async def retrieve(
        self, organization_id: str, query: str, limit: int, project_id: str | None = None
    ) -> Retrieval:
        vector, reason = await self.query_vector(query)

        def run() -> Retrieval:
            with self._database.connect() as db:
                return self.search(db, organization_id, query, limit, vector, reason, project_id)

        return await asyncio.to_thread(run)

    # --- indexado ------------------------------------------------------------------------------

    async def refresh(self, organization_id: str) -> None:
        """Tras un cambio de documentos: reconstruye ya el índice BM25 (para que no lo pague la
        primera consulta) y, si la búsqueda semántica está activa, calcula los vectores nuevos."""

        def warm() -> None:
            with self._database.connect() as db:
                self.lexical.warm(db, organization_id)

        await asyncio.to_thread(warm)
        if self.enabled:
            await self.index(organization_id)

    async def index(self, organization_id: str | None = None) -> dict[str, Any]:
        """Calcula los vectores que faltan (de una organización o de todas). Un indexado a la vez:
        el modelo corre en la misma CPU que el chat. Idempotente: INSERT OR IGNORE sobre
        UNIQUE(chunk_id, model). Un fallo deja el resto pendiente para el siguiente intento."""
        if not self.enabled or self._embedder is None:
            return {"indexed": 0, "status": "disabled"}
        async with self._index_lock:
            indexed = 0
            started = time.monotonic()
            while True:
                rows = await asyncio.to_thread(self._pending, organization_id, INDEX_BATCH)
                if not rows:
                    break
                try:
                    vectors = await self._embedder(
                        self.model, [r["content"] for r in rows], timeout=INDEX_TIMEOUT_SECONDS
                    )
                    blobs = [_normalized(v).tobytes() for v in vectors]
                except Exception as error:
                    log.warning("knowledge.index_failed", extra={"error": type(error).__name__})
                    return {"indexed": indexed, "status": "error", "error": type(error).__name__}
                dims = {len(b) // 4 for b in blobs}
                if len(dims) != 1:
                    return {"indexed": indexed, "status": "error", "error": "dimensions"}
                await asyncio.to_thread(self._store, rows, blobs, dims.pop())
                indexed += len(rows)
            log.info(
                "knowledge.indexed",
                extra={"chunks": indexed, "ms": round((time.monotonic() - started) * 1000)},
            )
            return {"indexed": indexed, "status": "ok"}

    def _pending(self, organization_id: str | None, batch: int) -> list[sqlite3.Row]:
        with self._database.connect() as db:
            return db.execute(
                """
                SELECT c.id, c.organization_id, c.content FROM document_chunks c
                JOIN documents d ON d.id = c.document_id
                LEFT JOIN embeddings e ON e.chunk_id = c.id AND e.model = ?
                WHERE e.id IS NULL AND d.deleted_at IS NULL
                  AND (? IS NULL OR c.organization_id = ?)
                ORDER BY c.organization_id, c.document_id, c.ordinal
                LIMIT ?
                """,
                (self.model, organization_id, organization_id, batch),
            ).fetchall()

    def _store(self, rows: list[sqlite3.Row], blobs: list[bytes], dimensions: int) -> None:
        with self._database.connect() as db:
            db.executemany(
                "INSERT OR IGNORE INTO embeddings"
                " (id, organization_id, chunk_id, model, dimensions, vector)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (str(uuid.uuid4()), r["organization_id"], r["id"], self.model, dimensions, b)
                    for r, b in zip(rows, blobs, strict=True)
                ],
            )

    def status(self, db: sqlite3.Connection) -> dict[str, Any]:
        """Cobertura del índice (sin contenido): fragmentos totales e indexados con el modelo."""
        row = db.execute(
            """
            SELECT COUNT(*) AS chunks, COUNT(e.id) AS indexed FROM document_chunks c
            JOIN documents d ON d.id = c.document_id
            LEFT JOIN embeddings e ON e.chunk_id = c.id AND e.model = ?
            WHERE d.deleted_at IS NULL
            """,
            (self.model,),
        ).fetchone()
        stale = db.execute(
            "SELECT COUNT(*) AS n FROM embeddings WHERE model <> ?", (self.model,)
        ).fetchone()["n"]
        return {
            "enabled": self.enabled,
            "model": self.model or None,
            "chunks": row["chunks"],
            "indexed": row["indexed"],
            "pending": row["chunks"] - row["indexed"],
            "other_model_vectors": stale,
        }


def _hits_for(
    db: sqlite3.Connection, organization_id: str, keys: list[tuple[str, int]]
) -> dict[tuple[str, int], docs.Hit]:
    """Fragmentos que solo encontró la vía semántica, en una consulta (sin N+1)."""
    where = " OR ".join("(c.document_id = ? AND c.ordinal = ?)" for _ in keys)
    params: list[Any] = [organization_id]
    for document_id, ordinal in keys:
        params += [document_id, ordinal]
    rows = db.execute(
        f"SELECT c.document_id, d.title, c.ordinal, c.content FROM document_chunks c"  # noqa: S608  # nosec B608 - solo «?»
        f" JOIN documents d ON d.id = c.document_id"
        f" WHERE c.organization_id = ? AND d.deleted_at IS NULL AND ({where})",
        params,
    ).fetchall()
    found = {}
    for r in rows:
        text = r["content"]
        snippet = (
            text if len(text) <= docs.SNIPPET_CHARS else text[: docs.SNIPPET_CHARS].rstrip() + "…"
        )
        found[(r["document_id"], r["ordinal"])] = docs.Hit(
            r["document_id"], r["title"], r["ordinal"], snippet, 0.0, text
        )
    return found


# --- evaluación ----------------------------------------------------------------------------------


async def evaluate(
    knowledge: Knowledge, organization_id: str, cases: list[dict[str, str]], k: int = 5
) -> dict[str, Any]:
    """Compara BM25 con híbrida en un conjunto propio de preguntas: cada caso es
    `{"question": ..., "expected": <título del documento que debería salir>}`.

    Métricas por modo: recall@k (la respuesta está entre los k primeros) y MRR (media de 1/posición;
    0 si no aparece). Criterio de aceptación de ADR-0058: híbrida >= BM25 en las dos."""
    if not cases:
        raise ValueError("Sin casos de evaluación")
    totals = {"lexical": [0, 0.0], "hybrid": [0, 0.0]}
    misses: dict[str, list[str]] = {"lexical": [], "hybrid": []}
    for case in cases:
        question, expected = case["question"], case["expected"]
        vector, reason = await knowledge.query_vector(question)
        with knowledge.database.connect() as db:
            runs = {
                "lexical": knowledge.search(db, organization_id, question, k, None),
                "hybrid": knowledge.search(db, organization_id, question, k, vector, reason),
            }
        for mode, found in runs.items():
            titles = [h.title for h in found.hits]
            if expected in titles:
                totals[mode][0] += 1
                totals[mode][1] += 1.0 / (titles.index(expected) + 1)
            else:
                misses[mode].append(question)
    n = len(cases)
    return {
        "cases": n,
        "k": k,
        "model": knowledge.model or None,
        **{
            mode: {
                "recall_at_k": round(hits / n, 3),
                "mrr": round(rr / n, 3),
                "misses": misses[mode],
            }
            for mode, (hits, rr) in totals.items()
        },
    }
