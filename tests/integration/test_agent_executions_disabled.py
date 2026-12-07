"""Por defecto la ejecución de agentes está desactivada: la ruta responde 404 sin consumir nada."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from tests.conftest import HEADERS


def test_execution_is_disabled_by_default(
    logged_in: Callable[..., TestClient], settings: Settings
) -> None:
    assert settings.agent_execution_enabled is False
    alice = logged_in("exec-disabled@example.com")
    project = alice.post("/api/projects", json={"name": "P"}, headers=HEADERS).json()["id"]
    item = alice.post(
        f"/api/projects/{project}/approvals",
        json={"tool": "python", "operation": "python.unittest", "params": {}},
        headers=HEADERS,
    ).json()
    alice.post(f"/api/approvals/{item['id']}/approve", headers=HEADERS)
    response = alice.post(
        f"/api/projects/{project}/executions",
        json={"approval_id": item["id"], "operation": "python.unittest", "params": {}},
        headers=HEADERS,
    )
    assert response.status_code == 404
    assert alice.get(f"/api/approvals/{item['id']}").json()["status"] == "approved"
    assert alice.get("/api/agent/execution").json() == {"enabled": False, "executor": None}
