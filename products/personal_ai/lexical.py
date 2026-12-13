"""BM25 con índice invertido en memoria (P2.1 de NEXARO AI 3.0, ADR-0058).

Mismos resultados que `documents.search`, que se mantiene como implementación de referencia: misma
tokenización, misma fórmula, mismo redondeo y mismo desempate (título y ordinal). La diferencia es
cuándo se trabaja:

- `documents.search` tokeniza todos los fragmentos de la organización en cada consulta (≈ 2 s con
  24 000 fragmentos).
- Aquí se tokenizan una vez por versión de la organización y la consulta solo recorre las listas
  de los términos que aparecen en ella, vectorizadas con numpy.

Memoria: una lista de apariciones por término, como `array` de int32 (índice de fragmento y
frecuencia), más la longitud de cada fragmento. Unos 20 MB en el peor caso (24 000 fragmentos).
"""

import math
import sqlite3
import threading
from array import array
from collections import Counter, OrderedDict
from dataclasses import dataclass

import numpy as np

from products.personal_ai import documents as docs

CACHE_ORGANIZATIONS = 8
_ROUNDING_MARGIN = 1e-4  # ver `_top`: cubre el redondeo a 4 decimales de `documents.search`


def organization_version(db: sqlite3.Connection, organization_id: str) -> tuple[int, int]:
    """Versión de los documentos de una organización: (creados, borrados). Los documentos se
    borran de forma lógica y nunca físicamente, así que los dos números solo crecen y cualquier alta
    o baja cambia la versión. `(COUNT, MAX(rowid))` sobre los fragmentos no basta: SQLite reutiliza
    los rowid más altos tras un borrado, y un documento nuevo del mismo tamaño daría la misma
    clave."""
    row = db.execute(
        "SELECT COUNT(*) AS created, COUNT(deleted_at) AS deleted FROM documents"
        " WHERE organization_id = ?",
        (organization_id,),
    ).fetchone()
    return int(row["created"]), int(row["deleted"])


@dataclass(frozen=True)
class _Index:
    chunk_ids: list[str]
    titles: list[str]
    projects: np.ndarray  # object: project_id de cada fragmento (None = de la organización)
    ordinals: np.ndarray  # int64, por fragmento
    lengths: np.ndarray  # float64, por fragmento
    average: float
    postings: dict[str, tuple[np.ndarray, np.ndarray]]  # término → (fragmentos, frecuencias)


class LexicalIndex:
    """Caché de índices BM25 por organización. Sin estado global: una instancia por aplicación."""

    def __init__(self) -> None:
        self._cache: OrderedDict[str, tuple[tuple[int, int], _Index]] = OrderedDict()
        self._lock = threading.Lock()  # la búsqueda corre en hilos (asyncio.to_thread)

    def _index(self, db: sqlite3.Connection, organization_id: str) -> _Index | None:
        version = organization_version(db, organization_id)
        with self._lock:
            cached = self._cache.get(organization_id)
            if cached is not None and cached[0] == version:
                self._cache.move_to_end(organization_id)
                return cached[1]
        rows = db.execute(
            """
            SELECT c.id, c.ordinal, c.content, d.title, d.project_id
            FROM document_chunks c JOIN documents d ON d.id = c.document_id
            WHERE c.organization_id = ? AND d.deleted_at IS NULL
            """,
            (organization_id,),
        ).fetchall()
        if not rows:
            with self._lock:
                self._cache.pop(organization_id, None)
            return None
        positions: dict[str, array[int]] = {}
        frequencies: dict[str, array[int]] = {}
        lengths: list[int] = []
        for i, row in enumerate(rows):
            counts = Counter(docs._tokens(row["content"]))
            lengths.append(sum(counts.values()))
            for term, tf in counts.items():
                if term not in positions:
                    positions[term], frequencies[term] = array("i"), array("i")
                positions[term].append(i)
                frequencies[term].append(tf)
        index = _Index(
            chunk_ids=[r["id"] for r in rows],
            titles=[r["title"] for r in rows],
            projects=np.array([r["project_id"] for r in rows], dtype=object),
            ordinals=np.array([r["ordinal"] for r in rows], dtype=np.int64),
            lengths=np.array(lengths, dtype=np.float64),
            # Mismo cálculo y orden de operaciones que `documents.search` (mismo float).
            average=sum(lengths) / len(lengths) or 1.0,
            postings={
                t: (
                    np.frombuffer(positions[t], dtype=np.int32).astype(np.int64),
                    np.frombuffer(frequencies[t], dtype=np.int32).astype(np.float64),
                )
                for t in positions
            },
        )
        with self._lock:
            self._cache[organization_id] = (version, index)
            self._cache.move_to_end(organization_id)
            while len(self._cache) > CACHE_ORGANIZATIONS:
                self._cache.popitem(last=False)
        return index

    def warm(self, db: sqlite3.Connection, organization_id: str) -> None:
        """Construye el índice ya (tras subir un documento) para que no lo pague la consulta."""
        self._index(db, organization_id)

    def search(
        self,
        db: sqlite3.Connection,
        organization_id: str,
        query: str,
        limit: int = 5,
        project_id: str | None = None,
    ) -> list[docs.Hit]:
        """Con `project_id`, solo fragmentos de documentos de ese proyecto (ADR-0059). Las
        estadísticas de BM25 (idf, longitud media) siguen siendo las de toda la organización:
        filtrar no cambia la puntuación de un fragmento, solo cuáles se devuelven."""
        terms = set(docs._tokens(query))
        if not terms:
            return []
        index = self._index(db, organization_id)
        if index is None:
            return []
        total = len(index.chunk_ids)
        k1, b = docs._BM25_K1, docs._BM25_B
        scores = np.zeros(total, dtype=np.float64)
        # Mismo orden de términos que `documents.search` (se itera el mismo tipo de conjunto con
        # los mismos elementos): la suma en coma flotante da exactamente el mismo resultado.
        for term in terms:
            found = index.postings.get(term)
            if found is None:
                continue
            where, tf = found
            frequency = len(where)
            idf = math.log(1 + (total - frequency + 0.5) / (frequency + 0.5))
            length = index.lengths[where]
            scores[where] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / index.average))
        if project_id is not None:
            scores[index.projects != project_id] = 0.0
        return self._top(db, organization_id, index, scores, limit)

    @staticmethod
    def _top(
        db: sqlite3.Connection,
        organization_id: str,
        index: _Index,
        scores: np.ndarray,
        limit: int,
    ) -> list[docs.Hit]:
        positive = np.flatnonzero(scores > 0)
        if positive.size == 0 or limit <= 0:
            return []
        # Preselección: el k-ésimo mejor bruto menos un margen. Cualquier fragmento por debajo
        # queda, tras redondear a 4 decimales, por debajo de al menos k fragmentos, así que no
        # puede entrar; los que están por encima se ordenan exactamente como en la referencia.
        if positive.size > limit:
            kth = np.partition(scores[positive], positive.size - limit)[positive.size - limit]
            positive = positive[scores[positive] >= kth - _ROUNDING_MARGIN]
        ranked = sorted(
            (
                (-round(float(scores[i]), 4), index.titles[i], int(index.ordinals[i]), int(i))
                for i in positive
            ),
        )[:limit]
        ids = [index.chunk_ids[i] for *_, i in ranked]
        placeholders = ",".join("?" * len(ids))
        content = {
            r["id"]: (r["document_id"], r["content"])
            for r in db.execute(
                f"SELECT id, document_id, content FROM document_chunks"  # noqa: S608  # nosec B608 - solo «?»
                f" WHERE organization_id = ? AND id IN ({placeholders})",
                (organization_id, *ids),
            ).fetchall()
        }
        hits = []
        for negative_score, title, ordinal, i in ranked:
            found = content.get(index.chunk_ids[i])
            if found is None:  # borrado entre la versión y esta lectura: se omite
                continue
            document_id, text = found
            snippet = (
                text
                if len(text) <= docs.SNIPPET_CHARS
                else text[: docs.SNIPPET_CHARS].rstrip() + "…"
            )
            hits.append(docs.Hit(document_id, title, ordinal, snippet, -negative_score, text))
        return hits
