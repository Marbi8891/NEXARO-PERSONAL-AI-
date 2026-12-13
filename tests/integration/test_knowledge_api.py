"""NEXARO Knowledge (ADR-0058) por API: indexado al subir, búsqueda híbrida en /search, /ask y el
chat con documentos, administración del índice y degradación a BM25."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from products.personal_ai.knowledge import Knowledge
from tests.conftest import HEADERS, FakeProvider, audit_actions
from tests.knowledge_fakes import FakeEmbedder

Factory = Callable[..., TestClient]
COCHE = "El coche rojo está aparcado en el garaje de la casa."
PERRO = "El perro duerme en el jardín todas las tardes."


@pytest.fixture
def embedder(app: Any, database: Database) -> FakeEmbedder:
    """Activa el índice semántico con un embedder falso (sin Ollama)."""
    fake = FakeEmbedder()
    app.state.ctx.personal_ai.knowledge = Knowledge(database, fake, "fake-embed")
    return fake


def setup_org(logged_in: Factory, slug: str = "acme") -> tuple[TestClient, str]:
    admin = logged_in("owner@example.com", role="admin")
    org = admin.post("/api/organizations", json={"name": slug, "slug": slug}, headers=HEADERS)
    return admin, str(org.json()["id"])


def upload(client: TestClient, org: str, title: str, content: str) -> None:
    response = client.post(
        f"/api/organizations/{org}/documents",
        json={"title": title, "content": content},
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text


def test_upload_indexes_in_background_and_search_is_hybrid(
    logged_in: Factory, embedder: FakeEmbedder
) -> None:
    admin, org = setup_org(logged_in)
    upload(admin, org, "Coche", COCHE)
    upload(admin, org, "Perro", PERRO)
    assert embedder.calls  # el TestClient ejecuta las tareas en segundo plano

    status = admin.get("/api/admin/knowledge/status").json()
    assert (status["enabled"], status["indexed"], status["pending"]) == (True, 2, 0)

    found = admin.get(f"/api/organizations/{org}/documents/search", params={"q": "automóvil"})
    assert found.status_code == 200
    body = found.json()
    assert body["mode"] == "hybrid"
    assert [r["title"] for r in body["results"]][:1] == ["Coche"]


def test_ask_uses_semantic_hits(
    logged_in: Factory, embedder: FakeEmbedder, provider: FakeProvider
) -> None:
    admin, org = setup_org(logged_in)
    upload(admin, org, "Coche", COCHE)
    response = admin.post(
        f"/api/organizations/{org}/documents/ask",
        json={"question": "¿Dónde está el automóvil?"},
        headers=HEADERS,
    )
    assert response.status_code == 200
    assert [s["title"] for s in response.json()["sources"]] == ["Coche"]
    assert "garaje" in provider.requests[-1].messages[-1].content


def test_chat_with_documents_uses_hybrid_retrieval(
    logged_in: Factory, embedder: FakeEmbedder, provider: FakeProvider
) -> None:
    admin, org = setup_org(logged_in)
    upload(admin, org, "Coche", COCHE)
    response = admin.post(
        "/api/chat",
        json={"message": "háblame del automóvil", "document_organization_id": org},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    assert [s["title"] for s in response.json()["sources"]] == ["Coche"]


def test_without_index_everything_works_as_before(logged_in: Factory) -> None:
    admin, org = setup_org(logged_in)
    upload(admin, org, "Coche", COCHE)
    body = admin.get(f"/api/organizations/{org}/documents/search", params={"q": "automóvil"}).json()
    assert body == {"results": [], "mode": "lexical"}
    exact = admin.get(f"/api/organizations/{org}/documents/search", params={"q": "coche"}).json()
    assert [r["title"] for r in exact["results"]] == ["Coche"]
    status = admin.get("/api/admin/knowledge/status").json()
    assert (status["enabled"], status["model"]) == (False, None)
    assert admin.post("/api/admin/knowledge/reindex", headers=HEADERS).status_code == 409


def test_ollama_down_at_query_time_answers_lexically(
    logged_in: Factory, embedder: FakeEmbedder
) -> None:
    admin, org = setup_org(logged_in)
    upload(admin, org, "Coche", COCHE)
    embedder.fail = ConnectionError("Ollama caído")
    body = admin.get(f"/api/organizations/{org}/documents/search", params={"q": "coche"}).json()
    assert body["mode"] == "lexical"
    assert [r["title"] for r in body["results"]] == ["Coche"]


def test_reindex_fills_what_failed_and_is_audited(
    logged_in: Factory, embedder: FakeEmbedder, database: Database
) -> None:
    admin, org = setup_org(logged_in)
    embedder.fail = ConnectionError("Ollama caído")
    upload(admin, org, "Coche", COCHE)  # el indexado falla: queda pendiente
    assert admin.get("/api/admin/knowledge/status").json()["pending"] == 1
    embedder.fail = None
    response = admin.post("/api/admin/knowledge/reindex", headers=HEADERS)
    assert response.status_code == 202
    assert response.json() == {"status": "scheduled", "model": "fake-embed"}
    assert admin.get("/api/admin/knowledge/status").json()["pending"] == 0
    assert "knowledge.reindex" in audit_actions(database)


@pytest.mark.security
def test_knowledge_admin_requires_admin_and_origin(
    logged_in: Factory, embedder: FakeEmbedder
) -> None:
    user = logged_in("user@example.com")
    admin = logged_in("admin@example.com", role="admin")
    assert user.get("/api/admin/knowledge/status").status_code == 403
    assert user.post("/api/admin/knowledge/reindex", headers=HEADERS).status_code == 403
    assert admin.post("/api/admin/knowledge/reindex").status_code == 403  # sin Origin


@pytest.mark.security
def test_hybrid_search_does_not_leak_between_organizations(
    logged_in: Factory, embedder: FakeEmbedder
) -> None:
    admin, org_a = setup_org(logged_in, "alfa")
    org_b = admin.post(
        "/api/organizations", json={"name": "beta", "slug": "beta"}, headers=HEADERS
    ).json()["id"]
    upload(admin, org_b, "Coche de beta", COCHE)
    upload(admin, org_a, "Perro de alfa", PERRO)
    body = admin.get(
        f"/api/organizations/{org_a}/documents/search", params={"q": "automóvil coche"}
    ).json()
    assert all("beta" not in r["title"] for r in body["results"])
    outsider = logged_in("outsider@example.com")
    assert (
        outsider.get(
            f"/api/organizations/{org_b}/documents/search", params={"q": "coche"}
        ).status_code
        == 404
    )
