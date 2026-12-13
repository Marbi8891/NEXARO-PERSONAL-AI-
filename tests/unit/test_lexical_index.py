"""P2.1 (ADR-0058): BM25 con índice invertido en memoria.

La garantía principal es la paridad: con cualquier corpus y consulta, `LexicalIndex.search`
devuelve exactamente lo mismo que `documents.search` (la referencia): mismos fragmentos, mismo
orden, misma puntuación redondeada y mismo extracto.
"""

import asyncio
import random
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database, begin_write
from products.personal_ai import documents as docs
from products.personal_ai.knowledge import Knowledge
from products.personal_ai.lexical import LexicalIndex, organization_version
from tests.knowledge_fakes import FakeEmbedder

VOCABULARY = [
    "contrato",
    "contratos",
    "contrata",
    "fianza",
    "fianzas",
    "alquiler",
    "alquileres",
    "Leganés",
    "leganes",
    "rescisión",
    "rescision",
    "preaviso",
    "días",
    "dias",
    "escrito",
    "tortilla",
    "huevos",
    "patatas",
    "fuego",
    "lento",
    "coche",
    "coches",
    "perro",
    "jardín",
    "jardin",
    "factura",
    "facturas",
    "IVA",
    "pago",
    "pagos",
    "plazo",
    "plazos",
    "el",
    "la",
    "de",
    "en",
    "y",
    "que",
    "los",
    "las",
    "un",
    "una",
]


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., str], database: Database) -> str:
    user = add_user("owner@example.com")
    with database.connect() as db:
        db.execute(
            "INSERT INTO organizations (id, name, slug, created_by) VALUES ('o', 'o', 'org-o', ?)",
            (user,),
        )
    return user


def add(database: Database, owner: str, title: str, content: str) -> str:
    with database.connect() as db:
        begin_write(db)
        return str(docs.create_document(db, "o", owner, title, content)["id"])


def remove(database: Database, document_id: str) -> None:
    with database.connect() as db:
        begin_write(db)
        assert docs.delete_document(db, "o", document_id)


def text(rng: random.Random, words: int) -> str:
    return " ".join(rng.choice(VOCABULARY) for _ in range(words))


@pytest.mark.parametrize("seed", range(6))
def test_same_results_as_the_reference_bm25(database: Database, owner: str, seed: int) -> None:
    rng = random.Random(seed)
    ids = []
    for d in range(rng.randint(5, 25)):
        paragraphs = [text(rng, rng.randint(3, 160)) for _ in range(rng.randint(1, 6))]
        ids.append(add(database, owner, f"Doc {d:02d}", "\n\n".join(paragraphs)))
    # Empates exactos: mismos términos en documentos distintos (desempate por título y ordinal).
    # El punto final no es un término, pero evita el rechazo por contenido duplicado.
    twin = text(rng, 40)
    add(database, owner, "Gemelo B", twin)
    add(database, owner, "Gemelo A", twin + " .")
    for document_id in rng.sample(ids, k=min(3, len(ids))):
        remove(database, document_id)

    index = LexicalIndex()
    queries = [text(rng, rng.randint(1, 6)) for _ in range(40)]
    queries += ["CONTRATOS de Leganés", "rescisión", "xyz inexistente", "el la de", twin[:60]]
    with database.connect() as db:
        for query in queries:
            for limit in (1, 4, 40):
                assert index.search(db, "o", query, limit) == docs.search(db, "o", query, limit), (
                    query,
                    limit,
                )


def test_empty_cases(database: Database, owner: str) -> None:
    index = LexicalIndex()
    with database.connect() as db:
        assert index.search(db, "o", "contrato", 5) == []  # organización sin documentos
    add(database, owner, "Contrato", "El contrato de alquiler.")
    with database.connect() as db:
        assert index.search(db, "o", "de la el", 5) == []  # solo palabras vacías
        assert index.search(db, "o", "contrato", 0) == []
        assert index.search(db, "otra", "contrato", 5) == []  # otra organización


def test_cache_follows_creations_and_deletions(database: Database, owner: str) -> None:
    index = LexicalIndex()
    first = add(database, owner, "Contrato", "El contrato de alquiler en Leganés.")
    with database.connect() as db:
        assert [h.title for h in index.search(db, "o", "contrato", 5)] == ["Contrato"]
    remove(database, first)
    with database.connect() as db:
        assert index.search(db, "o", "contrato", 5) == []
    add(database, owner, "Factura", "La factura del contrato con IVA.")
    with database.connect() as db:
        assert [h.title for h in index.search(db, "o", "contrato", 5)] == ["Factura"]


def test_version_changes_even_when_sqlite_reuses_rowids(database: Database, owner: str) -> None:
    """Borrar el último documento y subir otro del mismo tamaño reutiliza los rowid de sus
    fragmentos: (COUNT, MAX(rowid)) no cambiaría. La versión por documentos sí."""
    add(database, owner, "Uno", "primer texto del contrato")
    last = add(database, owner, "Dos", "segundo texto del perro")
    with database.connect() as db:
        before_rowids = db.execute(
            "SELECT COUNT(*) AS n, MAX(rowid) AS m FROM document_chunks"
        ).fetchone()
        before = organization_version(db, "o")
    remove(database, last)
    add(database, owner, "Tres", "tercer texto del coche")
    with database.connect() as db:
        after_rowids = db.execute(
            "SELECT COUNT(*) AS n, MAX(rowid) AS m FROM document_chunks"
        ).fetchone()
        after = organization_version(db, "o")
    assert tuple(before_rowids) == tuple(after_rowids)  # el caso que engañaba a la clave antigua
    assert before != after


def test_vector_cache_is_not_fooled_by_rowid_reuse(database: Database, owner: str) -> None:
    """Mismo escenario para la matriz de vectores de la fase 2."""
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    add(database, owner, "Receta", "la tortilla lleva huevos")
    last = add(database, owner, "Mascota", "el perro duerme")
    asyncio.run(knowledge.index())
    assert asyncio.run(knowledge.retrieve("o", "cachorro", 4)).hits[0].title == "Mascota"
    remove(database, last)
    add(database, owner, "Vehículo", "el coche rojo")
    asyncio.run(knowledge.index())
    titles = [h.title for h in asyncio.run(knowledge.retrieve("o", "automóvil", 4)).hits]
    assert titles[:1] == ["Vehículo"]
    assert "Mascota" not in [
        h.title for h in asyncio.run(knowledge.retrieve("o", "cachorro", 4)).hits
    ]


def test_refresh_builds_the_index_before_the_first_query(database: Database, owner: str) -> None:
    knowledge = Knowledge(database, None, "")
    add(database, owner, "Contrato", "El contrato de alquiler.")
    asyncio.run(knowledge.refresh("o"))
    with database.connect() as db:
        version = organization_version(db, "o")
    assert knowledge.lexical._cache["o"][0] == version  # ya construido, sin consultar
