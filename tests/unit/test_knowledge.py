"""NEXARO Knowledge (ADR-0058): índice semántico, fusión RRF y degradación a BM25."""

import asyncio
import sqlite3
from collections.abc import Callable

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ModelNotAvailableError, ProviderError, ProviderUnavailableError
from ai_gateway.providers.ollama.provider import OllamaProvider
from nexaro_core.database import Database, begin_write
from products.personal_ai import documents as docs
from products.personal_ai.knowledge import Knowledge
from tests.knowledge_fakes import FakeEmbedder

COCHE = "El coche rojo está aparcado en el garaje de la casa."
PERRO = "El perro duerme en el jardín todas las tardes."
TORTILLA = "Para la tortilla se baten huevos y se fríen patatas."


@pytest.fixture
def orgs(client: TestClient, add_user: Callable[..., str], database: Database) -> dict[str, str]:
    owner = add_user("owner@example.com")
    with database.connect() as db:
        for org in ("a", "b"):
            db.execute(
                "INSERT INTO organizations (id, name, slug, created_by) VALUES (?, ?, ?, ?)",
                (org, org, f"org-{org}", owner),
            )
    return {"owner": owner}


def add_doc(database: Database, org: str, owner: str, title: str, content: str) -> str:
    with database.connect() as db:
        begin_write(db)
        return str(docs.create_document(db, org, owner, title, content)["id"])


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def test_disabled_index_is_exactly_bm25(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    knowledge = Knowledge(database, None, "")
    assert not knowledge.enabled
    found = run(knowledge.retrieve("a", "coche", 4))
    with database.connect() as db:
        assert found.hits == docs.search(db, "a", "coche", 4)
    assert (found.mode, found.reason) == ("lexical", "disabled")
    assert run(knowledge.index()) == {"indexed": 0, "status": "disabled"}


def test_index_stores_normalized_vectors_once(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    add_doc(database, "a", orgs["owner"], "Perro", PERRO)
    embedder = FakeEmbedder()
    knowledge = Knowledge(database, embedder, "fake-embed")
    assert run(knowledge.index()) == {"indexed": 2, "status": "ok"}
    assert run(knowledge.index()) == {"indexed": 0, "status": "ok"}  # idempotente
    assert len(embedder.calls) == 1
    with database.connect() as db:
        rows = db.execute("SELECT dimensions, vector FROM embeddings").fetchall()
        assert knowledge.status(db)["pending"] == 0
    for row in rows:
        vector = np.frombuffer(row["vector"], dtype=np.float32)
        assert vector.shape == (row["dimensions"],)
        assert abs(float(np.linalg.norm(vector)) - 1.0) < 1e-5


def test_hybrid_finds_synonyms_that_bm25_misses(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    add_doc(database, "a", orgs["owner"], "Perro", PERRO)
    add_doc(database, "a", orgs["owner"], "Receta", TORTILLA)
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    run(knowledge.index())

    with database.connect() as db:
        assert docs.search(db, "a", "automóvil", 4) == []  # BM25 no lo encuentra
    found = run(knowledge.retrieve("a", "automóvil", 4))
    assert found.mode == "hybrid"
    assert [h.title for h in found.hits][:1] == ["Coche"]
    assert found.hits[0].content == COCHE  # el fragmento completo, como en BM25

    # Una coincidencia exacta sigue arriba: la fusión suma, no sustituye.
    exact = run(knowledge.retrieve("a", "tortilla", 4))
    assert exact.hits[0].title == "Receta"


def test_query_embedding_failure_falls_back_to_bm25(
    database: Database, orgs: dict[str, str]
) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    embedder = FakeEmbedder()
    knowledge = Knowledge(database, embedder, "fake-embed")
    run(knowledge.index())
    embedder.fail = ProviderUnavailableError("Ollama no está disponible")
    found = run(knowledge.retrieve("a", "coche", 4))
    assert (found.mode, found.reason) == ("lexical", "ProviderUnavailableError")
    assert [h.title for h in found.hits] == ["Coche"]


def test_index_failure_leaves_chunks_pending(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    embedder = FakeEmbedder()
    embedder.fail = ModelNotAvailableError("no descargado")
    knowledge = Knowledge(database, embedder, "fake-embed")
    result = run(knowledge.index())
    assert result["status"] == "error" and result["indexed"] == 0
    with database.connect() as db:
        assert knowledge.status(db)["pending"] == 1
    embedder.fail = None
    assert run(knowledge.index())["indexed"] == 1  # se recupera en el siguiente intento


def test_unindexed_organization_answers_lexically(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")  # sin indexar
    found = run(knowledge.retrieve("a", "coche", 4))
    assert (found.mode, found.reason) == ("lexical", "no_vectors")
    assert [h.title for h in found.hits] == ["Coche"]


@pytest.mark.security
def test_vectors_never_cross_organizations(database: Database, orgs: dict[str, str]) -> None:
    add_doc(database, "b", orgs["owner"], "Coche de B", COCHE)
    add_doc(database, "a", orgs["owner"], "Perro de A", PERRO)
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    run(knowledge.index())
    found = run(knowledge.retrieve("a", "automóvil vehículo", 4))
    assert all(h.title != "Coche de B" for h in found.hits)


def test_deleting_a_document_removes_vectors_and_refreshes_the_cache(
    database: Database, orgs: dict[str, str]
) -> None:
    doc_id = add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    add_doc(database, "a", orgs["owner"], "Perro", PERRO)
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    run(knowledge.index())
    assert run(knowledge.retrieve("a", "automóvil", 4)).hits[0].title == "Coche"  # caché cargada
    with database.connect() as db:
        begin_write(db)
        assert docs.delete_document(db, "a", doc_id)
        assert db.execute("SELECT COUNT(*) AS n FROM embeddings").fetchone()["n"] == 1
    assert all(h.title != "Coche" for h in run(knowledge.retrieve("a", "automóvil", 4)).hits)


def test_vectors_of_another_model_or_dimension_are_ignored(
    database: Database, orgs: dict[str, str]
) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    run(Knowledge(database, FakeEmbedder(dimensions=9), "old-model").index())
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    found = run(knowledge.retrieve("a", "automóvil", 4))
    assert found.mode == "lexical"  # los vectores de «old-model» no cuentan
    with database.connect() as db:
        status = knowledge.status(db)
    assert (status["pending"], status["other_model_vectors"]) == (1, 1)


def test_embeddings_table_enforces_tenant_and_uniqueness(
    database: Database, orgs: dict[str, str]
) -> None:
    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    with database.connect() as db:
        chunk = db.execute("SELECT id FROM document_chunks").fetchone()["id"]
        row = (chunk, "fake", 1, b"\x00\x00\x80?")
        db.execute(
            "INSERT INTO embeddings (id, organization_id, chunk_id, model, dimensions, vector)"
            " VALUES ('e1', 'a', ?, ?, ?, ?)",
            row,
        )
        with pytest.raises(sqlite3.IntegrityError):  # mismo fragmento y modelo
            db.execute(
                "INSERT INTO embeddings (id, organization_id, chunk_id, model, dimensions,"
                " vector) VALUES ('e2', 'a', ?, ?, ?, ?)",
                row,
            )
        with pytest.raises(sqlite3.IntegrityError):  # fragmento de A atribuido a B
            db.execute(
                "INSERT INTO embeddings (id, organization_id, chunk_id, model, dimensions,"
                " vector) VALUES ('e3', 'b', ?, 'otro', 1, ?)",
                (chunk, b"\x00\x00\x80?"),
            )


# --- Proveedor Ollama ----------------------------------------------------------------------------


def _ollama(handler: Callable[[httpx.Request], httpx.Response]) -> OllamaProvider:
    return OllamaProvider("http://ollama:11434", transport=httpx.MockTransport(handler))


def test_ollama_embed_sends_batch_and_parses_vectors() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = request.read()
        return httpx.Response(200, json={"embeddings": [[1, 0], [0, 1]]})

    vectors = run(_ollama(handler).embed("bge-m3", ["a", "b"], 5.0))
    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert seen["path"] == "/api/embed"
    assert b'"input":["a","b"]' in seen["body"].replace(b" ", b"")


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(404, json={"error": 'model "bge-m3" not found'}), ModelNotAvailableError),
        (httpx.Response(200, json={"embeddings": [[1, 0]]}), ProviderError),  # falta un vector
        (httpx.Response(200, json={"nada": 1}), ProviderError),
    ],
)
def test_ollama_embed_errors(response: httpx.Response, error: type[Exception]) -> None:
    with pytest.raises(error):
        run(_ollama(lambda _: response).embed("bge-m3", ["a", "b"], 5.0))


def test_evaluation_compares_modes_with_recall_and_mrr(
    database: Database, orgs: dict[str, str]
) -> None:
    from products.personal_ai.knowledge import evaluate

    add_doc(database, "a", orgs["owner"], "Coche", COCHE)
    add_doc(database, "a", orgs["owner"], "Perro", PERRO)
    add_doc(database, "a", orgs["owner"], "Receta", TORTILLA)
    knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    run(knowledge.index())
    cases = [
        {"question": "tortilla", "expected": "Receta"},  # las dos lo encuentran
        {"question": "automóvil", "expected": "Coche"},  # solo la híbrida
        {"question": "cachorro", "expected": "Perro"},  # solo la híbrida
    ]
    report = run(evaluate(knowledge, "a", cases, k=3))
    assert report["lexical"]["recall_at_k"] == pytest.approx(1 / 3, abs=1e-3)
    assert report["hybrid"]["recall_at_k"] == 1.0
    assert report["hybrid"]["mrr"] >= report["lexical"]["mrr"]
    assert report["lexical"]["misses"] == ["automóvil", "cachorro"]
    with pytest.raises(ValueError):
        run(evaluate(knowledge, "a", [], k=3))
