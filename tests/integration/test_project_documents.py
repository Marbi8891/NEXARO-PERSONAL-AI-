"""NEXARO Workspaces, fase 3 (ADR-0059): documentos de un proyecto.

Un documento de proyecto es un documento de la organización del proyecto con `project_id`. El chat
de una conversación del proyecto busca solo en ellos; sin documentos de proyecto, en toda la
organización (comportamiento anterior). Las reglas de la organización no cambian.
"""

import json
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from products.personal_ai.knowledge import Knowledge
from tests.conftest import HEADERS, FakeProvider, audit_actions
from tests.knowledge_fakes import FakeEmbedder

Factory = Callable[..., TestClient]
ORG_DOC = "La fianza del local de la organización equivale a dos mensualidades."
PROJECT_DOC = "La fianza del proyecto Atlas es de tres mensualidades por adelantado."


def setup(logged_in: Factory) -> tuple[TestClient, str, dict[str, Any]]:
    owner = logged_in("owner@example.com", role="admin")
    org = owner.post(
        "/api/organizations", json={"name": "Acme", "slug": "acme"}, headers=HEADERS
    ).json()["id"]
    project = owner.post(
        "/api/projects",
        json={"name": "Atlas", "document_organization_id": org},
        headers=HEADERS,
    ).json()
    return owner, org, project


def upload(
    client: TestClient, org: str, title: str, content: str, project: str | None = None
) -> Any:
    body: dict[str, Any] = {"title": title, "content": content}
    if project is not None:
        body["project_id"] = project
    return client.post(f"/api/organizations/{org}/documents", json=body, headers=HEADERS)


def stream(client: TestClient, body: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.post("/api/chat/stream", json=body, headers=HEADERS)
    assert response.status_code == 200, response.text
    return [
        json.loads(line[len("data: ") :])
        for line in response.text.split("\n\n")
        if line.startswith("data: ")
    ]


def sources(events: list[dict[str, Any]]) -> list[str]:
    found = [e for e in events if e["event"] == "sources"]
    return [s["title"] for s in found[0]["sources"]] if found else []


def test_upload_to_a_project_lists_and_shows_in_the_project(
    logged_in: Factory, database: Database
) -> None:
    owner, org, project = setup(logged_in)
    created = upload(owner, org, "Fianza Atlas", PROJECT_DOC, project["id"])
    assert created.status_code == 201
    assert created.json()["project_id"] == project["id"]
    upload(owner, org, "Fianza local", ORG_DOC)

    everything = owner.get(f"/api/organizations/{org}/documents").json()["documents"]
    assert {d["title"]: d["project_id"] for d in everything} == {
        "Fianza Atlas": project["id"],
        "Fianza local": None,
    }
    only = owner.get(
        f"/api/organizations/{org}/documents", params={"project_id": project["id"]}
    ).json()["documents"]
    assert [d["title"] for d in only] == ["Fianza Atlas"]
    detail = owner.get(f"/api/projects/{project['id']}").json()
    assert [d["title"] for d in detail["documents"]] == ["Fianza Atlas"]
    with database.connect() as db:
        events = [
            r["details"]
            for r in db.execute("SELECT details FROM audit_events WHERE action = 'document.create'")
        ]
    assert any(project["id"] in (d or "") for d in events)  # el proyecto queda auditado


@pytest.mark.security
def test_foreign_missing_or_other_org_projects_are_the_same_404(
    logged_in: Factory, database: Database
) -> None:
    owner, org, project = setup(logged_in)
    other_org = owner.post(
        "/api/organizations", json={"name": "Beta", "slug": "beta"}, headers=HEADERS
    ).json()["id"]
    # Proyecto de otro usuario que también es miembro de la organización.
    member = logged_in("member@example.com")
    owner.post(
        f"/api/organizations/{org}/members",
        json={"email": "member@example.com", "role": "member"},
        headers=HEADERS,
    )
    foreign = member.post(
        "/api/projects", json={"name": "Suyo", "document_organization_id": org}, headers=HEADERS
    ).json()
    responses = [
        upload(owner, org, "A", "texto a", foreign["id"]),  # proyecto ajeno
        upload(owner, other_org, "B", "texto b", project["id"]),  # otra organización
        upload(owner, org, "C", "texto c", "00000000-0000-0000-0000-000000000000"),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404]
    assert len({r.text for r in responses}) == 1
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"] == 0


def test_project_chat_searches_only_project_documents(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner, org, project = setup(logged_in)
    upload(owner, org, "Fianza local", ORG_DOC)
    upload(owner, org, "Fianza Atlas", PROJECT_DOC, project["id"])

    in_project = stream(
        owner,
        {
            "message": "¿cuánto es la fianza?",
            "project_id": project["id"],
            "document_organization_id": org,
        },
    )
    assert sources(in_project) == ["Fianza Atlas"]
    assert "dos mensualidades" not in provider.requests[-1].messages[-1].content

    # Siguiente turno de la misma conversación: sigue acotado al proyecto.
    conversation = in_project[0]["conversation_id"]
    again = stream(
        owner,
        {
            "message": "repite la fianza",
            "conversation_id": conversation,
            "document_organization_id": org,
        },
    )
    assert sources(again) == ["Fianza Atlas"]

    # Fuera del proyecto: toda la organización, como antes.
    outside = stream(owner, {"message": "¿cuánto es la fianza?", "document_organization_id": org})
    assert set(sources(outside)) == {"Fianza local", "Fianza Atlas"}


def test_project_without_documents_falls_back_to_the_organization(logged_in: Factory) -> None:
    owner, org, project = setup(logged_in)
    upload(owner, org, "Fianza local", ORG_DOC)
    events = stream(
        owner,
        {"message": "fianza", "project_id": project["id"], "document_organization_id": org},
    )
    assert sources(events) == ["Fianza local"]


def test_semantic_search_is_also_scoped_to_the_project(
    logged_in: Factory, app: Any, database: Database
) -> None:
    app.state.ctx.personal_ai.knowledge = Knowledge(database, FakeEmbedder(), "fake-embed")
    owner, org, project = setup(logged_in)
    upload(owner, org, "Coche de la organización", "El coche rojo está en el garaje.")
    upload(owner, org, "Perro del proyecto", "El perro duerme en el jardín.", project["id"])
    events = stream(
        owner,
        {"message": "automóvil", "project_id": project["id"], "document_organization_id": org},
    )
    assert "Coche de la organización" not in sources(events)


def test_deleting_the_project_keeps_its_documents_in_the_organization(
    logged_in: Factory, database: Database
) -> None:
    owner, org, project = setup(logged_in)
    upload(owner, org, "Fianza Atlas", PROJECT_DOC, project["id"])
    assert owner.delete(f"/api/projects/{project['id']}", headers=HEADERS).status_code == 204
    listed = owner.get(f"/api/organizations/{org}/documents").json()["documents"]
    assert [(d["title"], d["project_id"]) for d in listed] == [("Fianza Atlas", None)]
    events = stream(owner, {"message": "fianza", "document_organization_id": org})
    assert sources(events) == ["Fianza Atlas"]
    assert "project.delete" in audit_actions(database)


@pytest.mark.security
def test_project_detail_hides_documents_after_losing_organization_access(
    logged_in: Factory, database: Database
) -> None:
    owner, org, _ = setup(logged_in)
    member = logged_in("member@example.com")
    owner.post(
        f"/api/organizations/{org}/members",
        json={"email": "member@example.com", "role": "member"},
        headers=HEADERS,
    )
    project = member.post(
        "/api/projects", json={"name": "Mío", "document_organization_id": org}, headers=HEADERS
    ).json()
    assert upload(member, org, "Nota", "nota del miembro", project["id"]).status_code == 201
    assert len(member.get(f"/api/projects/{project['id']}").json()["documents"]) == 1
    with database.connect() as db:  # pierde la membresía
        db.execute(
            "DELETE FROM memberships WHERE organization_id = ? AND user_id = "
            "(SELECT id FROM users WHERE email = 'member@example.com')",
            (org,),
        )
    detail = member.get(f"/api/projects/{project['id']}")
    assert detail.status_code == 200 and detail.json()["documents"] is None


@pytest.mark.security
def test_database_enforces_project_rules_without_the_api(
    logged_in: Factory, database: Database
) -> None:
    owner, org, project = setup(logged_in)
    upload(owner, org, "Fianza Atlas", PROJECT_DOC, project["id"])
    upload(owner, org, "Fianza local", ORG_DOC)
    with database.connect() as db:
        member = db.execute(
            "INSERT INTO users (id, email, password_hash) VALUES ('m', 'm@x.es', 'h') RETURNING id"
        ).fetchone()["id"]
        with pytest.raises(sqlite3.IntegrityError):  # creado por alguien que no es el dueño
            db.execute(
                "INSERT INTO documents (id, organization_id, title, created_by, project_id)"
                " VALUES ('d1', ?, 't', ?, ?)",
                (org, member, project["id"]),
            )
        with pytest.raises(sqlite3.IntegrityError):  # mover un documento a un proyecto
            db.execute(
                "UPDATE documents SET project_id = ? WHERE title = 'Fianza local'",
                (project["id"],),
            )
