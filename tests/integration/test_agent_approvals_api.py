"""API de aprobaciones (APEX M2): el cliente pide y la persona decide con sesión. Nadie puede
consumir por HTTP ni aprobar con `approved=true`; lo ajeno responde 404; todo se audita."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from products.agent_runtime import approvals
from products.agent_runtime.approvals import ApprovalDenied, Operation
from tests.conftest import HEADERS, audit_actions

Factory = Callable[..., TestClient]
BODY = {"tool": "workspace", "operation": "write_file", "params": {"path": "a.txt"}}


def _project(client: TestClient, name: str = "Proyecto") -> str:
    response = client.post("/api/projects", json={"name": name}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _request(client: TestClient, project: str, **body: Any) -> Any:
    return client.post(f"/api/projects/{project}/approvals", json={**BODY, **body}, headers=HEADERS)


@pytest.fixture
def alice(logged_in: Factory) -> TestClient:
    return logged_in("approvals-alice@example.com")


@pytest.fixture
def bob(logged_in: Factory) -> TestClient:
    return logged_in("approvals-bob@example.com")


def test_request_then_approve_with_a_session(alice: TestClient, database: Database) -> None:
    project = _project(alice)
    created = _request(alice, project)
    assert created.status_code == 201
    item = created.json()
    assert item["status"] == "pending" and item["params"] == {"path": "a.txt"}
    approved = alice.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS).json()
    assert approved["status"] == "approved" and approved["digest"] == item["digest"]
    again = alice.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS)
    assert again.status_code == 409
    listed = alice.get("/api/approvals", params={"status": "approved"}).json()["approvals"]
    assert [a["id"] for a in listed] == [item["id"]]
    assert {"agent_approval.request", "agent_approval.approve"} <= set(audit_actions(database))


def test_client_cannot_self_approve_with_a_flag(alice: TestClient) -> None:
    project = _project(alice)
    sent = _request(alice, project, approved=True, status="approved")
    assert sent.status_code == 201 and sent.json()["status"] == "pending"


def test_there_is_no_http_route_to_consume(alice: TestClient, app: Any) -> None:
    paths = {getattr(route, "path", "") for route in app.routes}
    assert not any("consume" in path or "/use" in path for path in paths)
    project = _project(alice)
    item = _request(alice, project).json()
    assert alice.post(f"/api/approvals/{item['id']}/consume", headers=HEADERS).status_code in (
        404,
        405,
    )


def test_another_user_cannot_see_or_decide(alice: TestClient, bob: TestClient) -> None:
    project = _project(alice)
    item = _request(alice, project).json()
    assert bob.get(f"/api/approvals/{item['id']}").status_code == 404
    assert bob.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS).status_code == 404
    assert bob.post(f"/api/approvals/{item['id']}/reject", headers=HEADERS).status_code == 404
    assert bob.get("/api/approvals").json()["approvals"] == []
    assert _request(bob, project).status_code == 404  # proyecto ajeno
    assert alice.get(f"/api/approvals/{item['id']}").json()["status"] == "pending"


def test_reject_and_validation(alice: TestClient) -> None:
    project = _project(alice)
    item = _request(alice, project).json()
    assert alice.post(f"/api/approvals/{item['id']}/reject", headers=HEADERS).json()["status"] == (
        "rejected"
    )
    assert _request(alice, project, tool="Shell; rm").status_code == 422
    assert _request(alice, project, ttl_seconds=5).status_code == 422
    assert _request(alice, project, params={"x": "y" * 20000}).status_code == 422


def test_mutations_need_origin_and_session(alice: TestClient, client: TestClient) -> None:
    project = _project(alice)
    no_origin = alice.post(f"/api/projects/{project}/approvals", json=BODY)
    assert no_origin.status_code == 403
    assert client.get("/api/approvals").status_code == 401
    item = _request(alice, project).json()
    assert alice.post(f"/api/approvals/{item['id']}/approve").status_code == 403
    assert client.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS).status_code == 401


def test_api_keys_cannot_reach_approvals(alice: TestClient) -> None:
    # Las claves de API solo autentican /api/v1; aquí sin cookie de sesión no hay acceso.
    bare = TestClient(alice.app)
    response = bare.get("/api/approvals", headers={"Authorization": "Bearer nxr_falsa"})
    assert response.status_code == 401


def test_server_side_consumption_after_human_approval(
    alice: TestClient, database: Database
) -> None:
    project = _project(alice)
    item = _request(alice, project).json()
    user_id = alice.get("/api/auth/me").json()["user"]["id"]
    operation = Operation(user_id, project, "workspace", "write_file", {"path": "a.txt"})
    with database.connect() as db, pytest.raises(ApprovalDenied):
        approvals.consume(db, item["id"], operation)  # aún pendiente
    alice.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS)
    with database.connect() as db:
        assert approvals.consume(db, item["id"], operation)["status"] == "used"
    with database.connect() as db, pytest.raises(ApprovalDenied):
        approvals.consume(db, item["id"], operation)
    assert alice.get(f"/api/approvals/{item['id']}").json()["status"] == "used"
