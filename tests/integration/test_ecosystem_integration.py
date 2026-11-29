"""Integración entre experiencias y servicios compartidos (ADR-0029).

Cada test recorre un camino real de punta a punta: experiencia → contexto del proyecto →
gateway → registro de uso. Sin dobles del código bajo prueba salvo el proveedor de IA.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from ai_gateway.gateway import Gateway, Route
from ai_gateway.schemas import ChatMessage, CompletionRequest, CompletionResult
from ai_gateway.usage import UsageStore
from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from tests.conftest import HEADERS, FakeProvider
from tests.integration.test_api_keys import call, make_key, setup_org

Factory = Callable[..., TestClient]

SUMMARY: dict[str, Any] = {
    "name": "taller.csv",
    "rows": 2,
    "columns": [{"name": "importe", "type": "number", "missing": 0, "unique": 2}],
    "sample": [[10], [20]],
}


def project(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/api/projects", json={"name": "Antivirus", **body}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return dict(response.json())


def stream(client: TestClient, body: dict[str, Any]) -> None:
    with client.stream("POST", "/api/chat/stream", json=body, headers=HEADERS) as response:
        assert response.status_code == 200
        response.read()


# ---------- Chat → AI Router: atribución ----------


def test_chat_requests_carry_experience_agent_and_project(
    logged_in: Factory, provider: FakeProvider
) -> None:
    user = logged_in("user@example.com")
    owned = project(user, instructions="Responde con el formato del informe técnico.")
    stream(user, {"message": "hola", "agent": "security", "project_id": owned["id"]})
    sent = provider.requests[-1]
    assert (sent.experience, sent.agent, sent.project_id) == ("chat", "security", owned["id"])
    assert "formato del informe técnico" in sent.messages[0].content

    stream(user, {"message": "sin proyecto"})
    loose = provider.requests[-1]
    assert (loose.experience, loose.agent, loose.project_id) == ("chat", "general", None)


def test_api_key_calls_are_attributed_to_the_api_not_the_chat(
    logged_in: Factory, client: TestClient, provider: FakeProvider
) -> None:
    admin, org = setup_org(logged_in)
    secret = make_key(admin, org)["secret"]
    assert call(client, secret).status_code == 200
    sent = provider.requests[-1]
    assert (sent.experience, sent.agent, sent.project_id) == ("api", "general", None)


# ---------- Writing → Project context ----------


def test_writing_in_a_project_uses_its_instructions_agent_and_attribution(
    logged_in: Factory, provider: FakeProvider
) -> None:
    user = logged_in("user@example.com")
    owned = project(user, instructions="Usa siempre la terminología del NIST.", agent="research")
    document = user.post(
        "/api/writing",
        json={"title": "Informe", "kind": "report", "project_id": owned["id"]},
        headers=HEADERS,
    ).json()
    response = user.post(
        f"/api/writing/{document['id']}/assist",
        json={"action": "improve", "text": "texto"},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    sent = provider.requests[-1]
    assert "terminología del NIST" in sent.messages[0].content
    assert "MODO ESCRITURA" in sent.messages[0].content, "las reglas de Writing siguen"
    assert (sent.experience, sent.agent, sent.project_id) == ("writing", "research", owned["id"])


def test_writing_without_project_keeps_its_default_agent(
    logged_in: Factory, provider: FakeProvider
) -> None:
    user = logged_in("user@example.com")
    document = user.post("/api/writing", json={"title": "Carta"}, headers=HEADERS).json()
    user.post(
        f"/api/writing/{document['id']}/assist",
        json={"action": "grammar", "text": "texto"},
        headers=HEADERS,
    )
    sent = provider.requests[-1]
    assert (sent.experience, sent.agent, sent.project_id) == ("writing", "productivity", None)
    assert "CONTEXTO DEL PROYECTO" not in sent.messages[0].content


# ---------- Data Lab → Project context y permisos compartidos ----------


def test_datalab_can_work_inside_an_own_project_only(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner = logged_in("owner@example.com")
    owned = project(owner, instructions="Las cifras son en euros sin IVA.")
    answer = owner.post(
        "/api/datalab/analyze",
        json={"question": "¿total?", "summary": SUMMARY, "project_id": owned["id"]},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    sent = provider.requests[-1]
    assert "euros sin IVA" in sent.messages[0].content
    assert (sent.experience, sent.agent, sent.project_id) == ("datalab", "data", owned["id"])

    calls = len(provider.requests)
    other = logged_in("other@example.com")
    refused = other.post(
        "/api/datalab/analyze",
        json={"question": "¿total?", "summary": SUMMARY, "project_id": owned["id"]},
        headers=HEADERS,
    )
    assert refused.status_code == 404, "un proyecto ajeno no existe para ti"
    assert len(provider.requests) == calls, "no llega al modelo"


# ---------- Writing → Knowledge (servicio de documentos existente) ----------


def test_writing_content_goes_to_knowledge_through_the_documents_api(
    logged_in: Factory, provider: FakeProvider
) -> None:
    """La interfaz de Writing guarda en Conocimiento con el endpoint de documentos existente:
    mismo permiso (documents:write) y mismo índice que cualquier documento."""
    owner = logged_in("owner@example.com", role="admin")
    org = owner.post(
        "/api/organizations", json={"name": "Acme", "slug": "acme"}, headers=HEADERS
    ).json()["id"]
    document = owner.post(
        "/api/writing",
        json={"title": "Política de copias", "content": "Las copias se cifran con AES-256."},
        headers=HEADERS,
    ).json()
    saved = owner.post(
        f"/api/organizations/{org}/documents",
        json={
            "title": document["title"],
            "content": document["content"],
            "source": "Writing",
        },
        headers=HEADERS,
    )
    assert saved.status_code == 201, saved.text
    hits = owner.get(f"/api/organizations/{org}/documents/search?q=cifran").json()
    assert any("AES-256" in hit["snippet"] for hit in hits["results"])

    asked = owner.post(
        f"/api/organizations/{org}/documents/ask",
        json={"question": "¿Cómo se cifran las copias?"},
        headers=HEADERS,
    )
    assert asked.status_code == 200, asked.text
    sent = provider.requests[-1]
    assert (sent.experience, sent.agent, sent.organization_id) == ("knowledge", "general", org)

    outsider = logged_in("outsider@example.com")
    denied = outsider.post(
        f"/api/organizations/{org}/documents",
        json={"title": "x", "content": "y"},
        headers=HEADERS,
    )
    assert denied.status_code in (403, 404), "sin pertenencia no se escribe en Conocimiento"


# ---------- AI Router → registro de uso con atribución (persistencia) ----------


class _Ok:
    name = "local"

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        return CompletionResult(content="ok", model=request.model, provider="local")

    async def health(self) -> bool:
        return True


def test_gateway_persists_attribution_and_admin_sees_it_by_experience(tmp_path: Path) -> None:
    database = Database(tmp_path / "nexaro.db")
    database.ensure_parent()
    migrate(database)
    store = UsageStore(database)
    gateway = Gateway({"local": _Ok()}, [Route("local", "m")], usage=store)

    def call(**attribution: Any) -> None:
        request = CompletionRequest(
            model="m", messages=[ChatMessage(role="user", content="privado")], **attribution
        )
        asyncio.run(gateway.complete(request))

    call(experience="writing", agent="productivity", project_id="p1")
    call(experience="writing", agent="productivity")
    call(experience="chat", agent="general")
    call()  # sin atribuir (p. ej. llamadas anteriores)

    with database.connect() as db:
        stored = db.execute(
            "SELECT experience, agent, project_id FROM model_usage ORDER BY id"
        ).fetchall()
        dump = " ".join(str(tuple(r)) for r in db.execute("SELECT * FROM model_usage"))
    assert tuple(stored[0]) == ("writing", "productivity", "p1")
    assert "privado" not in dump, "nunca se guarda el contenido"
    by = {(r["experience"], r["agent"]): r["requests"] for r in store.by_experience()}
    assert by == {
        ("writing", "productivity"): 2,
        ("chat", "general"): 1,
        ("sin atribuir", ""): 1,
    }


def test_usage_by_experience_is_admin_only(logged_in: Factory) -> None:
    admin = logged_in("admin@example.com", role="admin")
    body = admin.get("/api/admin/usage").json()
    assert "by_experience" in body
    assert logged_in("user@example.com").get("/api/admin/usage").status_code == 403
