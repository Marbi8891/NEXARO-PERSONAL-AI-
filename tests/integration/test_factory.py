"""Fábrica de software (ADR-0036): encargos, requisitos, desglose, presupuesto, propuestas de la
IA (con un proveedor de pruebas) y propuesta en Writing."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.schemas import CompletionRequest, CompletionResult
from nexaro_core.database import Database
from tests.conftest import HEADERS, FakeProvider, audit_actions

Factory = Callable[..., TestClient]
BASE = "/api/factory/engagements"


class ScriptedProvider(FakeProvider):
    def __init__(self) -> None:
        super().__init__()
        self.reply = ""

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        return CompletionResult(content=self.reply, model=request.model, provider=self.name)


@pytest.fixture
def provider() -> ScriptedProvider:
    return ScriptedProvider()


def create(client: TestClient, **body: Any) -> dict[str, Any]:
    data = {"client_name": "Peluquería Ana", "title": "Web de reservas", **body}
    response = client.post(BASE, json=data, headers=HEADERS)
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_create_with_defaults_and_project(logged_in: Factory, database: Database) -> None:
    ana = logged_in("ana@example.com")
    engagement = create(ana, brief="Reservas online.", create_project=True)
    assert engagement["status"] == "brief"
    assert (engagement["vat_bp"], engagement["contingency_pct"]) == (2100, 10)
    assert engagement["budget"]["total_cents"] == 0
    project = ana.get(f"/api/projects/{engagement['project_id']}").json()
    assert project["name"] == "Web de reservas (Peluquería Ana)"
    # Un segundo encargo con el mismo título no choca con el nombre del proyecto.
    second = create(ana, create_project=True)
    assert second["project_id"] != engagement["project_id"]
    listed = ana.get(BASE).json()["engagements"]
    assert {e["id"] for e in listed} == {engagement["id"], second["id"]}
    assert "factory.create" in audit_actions(database)


def test_requirements_work_items_and_budget(logged_in: Factory) -> None:
    ana = logged_in("ana@example.com")
    path = f"{BASE}/{create(ana)['id']}"
    reqs = [
        {"kind": "funcional", "text": "Reservar cita online", "origin": "ia"},
        {"kind": "pregunta", "text": "¿Pagos online?"},
    ]
    saved = ana.put(f"{path}/requirements", json={"items": reqs}, headers=HEADERS).json()
    assert [r["text"] for r in saved["requirements"]] == ["Reservar cita online", "¿Pagos online?"]
    items = [
        {"phase": "Desarrollo", "description": "Formulario", "hours": 12.5},
        {"phase": "Pruebas", "description": "E2E", "hours": 7.25},
    ]
    ana.put(f"{path}/work-items", json={"items": items}, headers=HEADERS)
    updated = ana.patch(
        path, json={"hourly_rate_cents": 4500, "status": "presupuesto"}, headers=HEADERS
    ).json()
    assert updated["status"] == "presupuesto"
    assert updated["budget"]["total_cents"] == 118293  # mismo cálculo que el test unitario
    listed = ana.get(BASE).json()["engagements"][0]
    assert listed["hours"] == 19.75
    bad = ana.put(
        f"{path}/work-items",
        json={"items": [{"phase": "X", "description": "Y", "hours": 0}]},
        headers=HEADERS,
    )
    assert bad.status_code == 422
    assert ana.patch(path, json={"status": "inventado"}, headers=HEADERS).status_code == 422


def test_ai_suggestions_are_parsed_and_not_saved(
    logged_in: Factory, provider: ScriptedProvider
) -> None:
    ana = logged_in("ana@example.com")
    engagement = create(ana, brief="Reservas online para dos peluqueras.")
    path = f"{BASE}/{engagement['id']}"
    provider.reply = "Claro:\nF: Reservar cita\nNF: Accesible WCAG AA\nP: ¿Pagos?"
    body = ana.post(f"{path}/requirements/suggest", json={}, headers=HEADERS).json()
    assert [i["kind"] for i in body["items"]] == ["funcional", "no_funcional", "pregunta"]
    assert body["ignored_lines"] == 1 and body["refused"] is False
    sent = provider.requests[-1]
    assert sent.experience == "factory"
    assert (
        "<encargo>" in sent.messages[-1].content
        and "FÁBRICA DE SOFTWARE" in sent.messages[0].content
    )
    assert ana.get(path).json()["requirements"] == [], "la propuesta no se guarda sola"

    provider.reply = "Desarrollo | Formulario | 6\nPruebas | E2E | 999"
    work = ana.post(f"{path}/work-items/suggest", json={"temperature": 0.2}, headers=HEADERS).json()
    assert [(i["phase"], i["hours"]) for i in work["items"]] == [("Desarrollo", 6.0)]
    assert work["ignored_lines"] == 1
    assert provider.requests[-1].temperature == 0.2


def test_suggestions_need_a_brief(logged_in: Factory, provider: ScriptedProvider) -> None:
    ana = logged_in("ana@example.com")
    path = f"{BASE}/{create(ana)['id']}"
    response = ana.post(f"{path}/requirements/suggest", json={}, headers=HEADERS)
    assert response.status_code == 422 and provider.requests == []


def test_proposal_goes_to_writing_and_updates_with_versions(
    logged_in: Factory, database: Database
) -> None:
    ana = logged_in("ana@example.com")
    engagement = create(ana, brief="Reservas online.", create_project=True)
    path = f"{BASE}/{engagement['id']}"
    first = ana.post(f"{path}/proposal", headers=HEADERS).json()
    assert first["created"] is True
    document = ana.get(f"/api/writing/{first['document_id']}").json()
    assert document["kind"] == "proposal" and document["project_id"] == engagement["project_id"]
    assert "# Propuesta: Web de reservas" in document["content"]
    ana.patch(path, json={"title": "Web de reservas v2"}, headers=HEADERS)
    again = ana.post(f"{path}/proposal", headers=HEADERS).json()
    assert again["created"] is False and again["document_id"] == first["document_id"]
    assert again["version"] == first["version"] + 1, "Writing conserva la versión anterior"
    # Si el encargo cambia de proyecto, la propuesta lo sigue al actualizarse.
    other = ana.post("/api/projects", json={"name": "Otro proyecto"}, headers=HEADERS).json()
    assert ana.patch(path, json={"project_id": other["id"]}, headers=HEADERS).status_code == 200
    ana.post(f"{path}/proposal", headers=HEADERS)
    moved = ana.get(f"/api/writing/{first['document_id']}").json()
    assert moved["project_id"] == other["id"]
    # Si el usuario borra la propuesta en Writing, se crea otra.
    ana.delete(f"/api/writing/{first['document_id']}", headers=HEADERS)
    third = ana.post(f"{path}/proposal", headers=HEADERS).json()
    assert third["created"] is True
    # Borrar el encargo conserva el proyecto y la propuesta.
    assert ana.delete(path, headers=HEADERS).status_code == 204
    assert ana.get(f"/api/writing/{third['document_id']}").status_code == 200
    assert ana.get(f"/api/projects/{engagement['project_id']}").status_code == 200
    assert ana.get(f"/api/projects/{other['id']}").status_code == 200
    assert "factory.proposal" in audit_actions(database)


def test_validation_and_origin(client: TestClient, logged_in: Factory) -> None:
    assert client.get(BASE).status_code == 401
    ana = logged_in("ana@example.com")
    assert (
        ana.post(BASE, json={"client_name": "", "title": "x"}, headers=HEADERS).status_code == 422
    )
    bad = ana.post(
        BASE, json={"client_name": "A", "title": "B"}, headers={"Origin": "https://evil.example"}
    )
    assert bad.status_code == 403
    assert (
        ana.post(
            BASE, json={"client_name": "A", "title": "B", "vat_bp": 20000}, headers=HEADERS
        ).status_code
        == 422
    )
