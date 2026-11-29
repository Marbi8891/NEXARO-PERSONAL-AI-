"""Writing y Data Lab con los agentes del proyecto (ADR-0031).

El agente preferido de un proyecto se resuelve con el MISMO perfil que el chat: integrado,
personal activo del usuario o de organización con `agents:run`. Si ya no se puede usar, la
experiencia vuelve a su agente integrado sin filtrar nada del agente inaccesible.
"""

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import HEADERS, FakeProvider
from tests.integration.test_org_agents import add, create_org

Factory = Callable[..., TestClient]
SUMMARY: dict[str, Any] = {
    "name": "taller.csv",
    "rows": 2,
    "columns": [{"name": "importe", "type": "number", "missing": 0, "unique": 2}],
    "sample": [[10], [20]],
}


def personal_agent(client: TestClient, **data: Any) -> str:
    body = {
        "name": "Redactor del taller",
        "base_agent": "research",
        "instructions": "Firma siempre como Taller Ruiz.",
        **data,
    }
    response = client.post("/api/agents/custom", json=body, headers=HEADERS)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def project(client: TestClient, agent: str) -> str:
    response = client.post(
        "/api/projects", json={"name": "Taller", "agent": agent}, headers=HEADERS
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def assist(client: TestClient, project_id: str) -> Any:
    document = client.post(
        "/api/writing", json={"title": "Carta", "project_id": project_id}, headers=HEADERS
    ).json()
    return client.post(
        f"/api/writing/{document['id']}/assist",
        json={"action": "improve", "text": "texto"},
        headers=HEADERS,
    )


def test_writing_uses_the_projects_personal_agent_like_the_chat(
    logged_in: Factory, provider: FakeProvider
) -> None:
    user = logged_in("user@example.com")
    agent = personal_agent(user, model="qwen2.5:3b")
    response = assist(user, project(user, agent))
    assert response.status_code == 200, response.text
    sent = provider.requests[-1]
    system = sent.messages[0].content
    assert "Firma siempre como Taller Ruiz." in system, "instrucciones del agente personal"
    assert "MODO ESCRITURA" in system, "las reglas de Writing siguen"
    assert system.index("Firma siempre") < system.index("MODO ESCRITURA")
    assert sent.agent == "research", "se atribuye al agente base"
    assert sent.model_override == "qwen2.5:3b", "modelo del agente si el proyecto no fija otro"


def test_a_disabled_agent_falls_back_without_its_instructions(
    logged_in: Factory, provider: FakeProvider
) -> None:
    user = logged_in("user@example.com")
    agent = personal_agent(user)
    project_id = project(user, agent)
    user.patch(f"/api/agents/custom/{agent}", json={"status": "disabled"}, headers=HEADERS)
    assert assist(user, project_id).status_code == 200
    sent = provider.requests[-1]
    assert "Taller Ruiz" not in sent.messages[0].content
    assert sent.agent == "productivity"


def test_another_users_agent_never_leaks_into_a_project(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner = logged_in("owner@example.com")
    foreign = personal_agent(owner, instructions="SECRETO del otro usuario.")
    intruder = logged_in("intruder@example.com")
    # El proyecto solo guarda el id como preferencia; usarlo no debe filtrar nada del agente.
    assert assist(intruder, project(intruder, foreign)).status_code == 200
    assert "SECRETO" not in provider.requests[-1].messages[0].content
    assert provider.requests[-1].agent == "productivity"


def test_datalab_uses_an_organization_agent_while_membership_lasts(
    logged_in: Factory, provider: FakeProvider
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    member = logged_in("member@example.com")
    member_id = add(owner, org, "member@example.com", "member")
    shared = owner.post(
        f"/api/organizations/{org}/agents",
        json={"name": "Analista", "base_agent": "data", "instructions": "Usa euros sin IVA."},
        headers=HEADERS,
    ).json()["id"]
    project_id = project(member, shared)

    def analyze() -> Any:
        return member.post(
            "/api/datalab/analyze",
            json={"question": "¿total?", "summary": SUMMARY, "project_id": project_id},
            headers=HEADERS,
        )

    assert analyze().status_code == 200
    assert "Usa euros sin IVA." in provider.requests[-1].messages[0].content
    assert provider.requests[-1].agent == "data"

    owner.delete(f"/api/organizations/{org}/members/{member_id}", headers=HEADERS)
    assert analyze().status_code == 200, "sin permiso no falla: vuelve al agente propio"
    assert "Usa euros sin IVA." not in provider.requests[-1].messages[0].content
