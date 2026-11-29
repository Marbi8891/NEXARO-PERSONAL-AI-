"""Instalar y desinstalar modelos desde Administración (ADR-0033), con el gateway real y un
proveedor de pruebas que imita /api/pull y /api/delete (no es una prueba contra Ollama real)."""

import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ModelNotAvailableError, ProviderError
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from nexaro_api.main import create_app
from nexaro_api.routers import admin as admin_router
from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.conftest import HEADERS, audit_actions
from tests.integration.test_model_selection import ListingFake

Factory = Callable[..., TestClient]


class ManagingFake(ListingFake):
    def __init__(self) -> None:
        super().__init__()
        self.pull_error: Exception | None = None

    async def pull_model(self, model: str) -> AsyncIterator[dict[str, Any]]:
        yield {"status": "pulling manifest", "total": None, "completed": None}
        if self.pull_error is not None:
            raise self.pull_error
        yield {"status": "downloading", "total": 100, "completed": 100}
        self.installed.append(model)
        yield {"status": "success", "total": None, "completed": None}

    async def delete_model(self, model: str) -> bool:
        if model not in self.installed:
            return False
        self.installed.remove(model)
        return True


@pytest.fixture
def provider() -> ManagingFake:
    return ManagingFake()


@pytest.fixture
def app(settings: Settings, provider: ManagingFake) -> Any:
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    return create_app(settings, chat_provider=gateway)


def events(response: Any) -> list[dict[str, Any]]:
    return [json.loads(x[6:]) for x in response.text.splitlines() if x.startswith("data: ")]


def pull(client: TestClient, model: str, headers: dict[str, str] = HEADERS) -> Any:
    return client.post("/api/admin/models/pull", json={"model": model}, headers=headers)


def test_only_admins_with_valid_origin_can_manage_models(
    client: TestClient, logged_in: Factory
) -> None:
    assert pull(client, "phi4-mini").status_code == 401
    user = logged_in("user@example.com")
    assert pull(user, "phi4-mini").status_code == 403
    assert user.delete("/api/admin/models?name=llama3.2:latest", headers=HEADERS).status_code == 403
    admin = logged_in("admin@example.com", role="admin")
    assert pull(admin, "phi4-mini", {"Origin": "https://evil.example"}).status_code == 403
    assert pull(admin, "-rf /").status_code == 422
    assert pull(admin, "x" * 201).status_code == 422


def test_pull_streams_progress_installs_and_audits(
    logged_in: Factory, provider: ManagingFake, database: Database
) -> None:
    admin = logged_in("admin@example.com", role="admin")
    response = pull(admin, "phi4-mini")
    assert response.status_code == 200
    items = events(response)
    assert [e["event"] for e in items] == ["start", "progress", "progress", "progress", "done"]
    assert items[2]["total"] == 100
    assert "phi4-mini" in [m["name"] for m in admin.get("/api/models").json()["models"]]
    assert audit_actions(database)[-1] == "admin.model_pull"
    with database.connect() as db:
        row = db.execute("SELECT outcome, target_id FROM audit_events ORDER BY id DESC").fetchone()
    assert (row["outcome"], row["target_id"]) == ("success", "phi4-mini")


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ModelNotAvailableError("Ese modelo no existe"), "Ese modelo no existe"),
        (ProviderError("http://ollama:11434 caído"), "Ollama no ha podido descargar el modelo"),
    ],
)
def test_pull_errors_are_reported_without_internal_details(
    logged_in: Factory, provider: ManagingFake, error: Exception, message: str
) -> None:
    provider.pull_error = error
    items = events(pull(logged_in("admin@example.com", role="admin"), "no-existe"))
    assert items[-1] == {"event": "error", "message": message}
    assert "11434" not in json.dumps(items)


def test_only_one_download_at_a_time(logged_in: Factory) -> None:
    admin = logged_in("admin@example.com", role="admin")

    async def hold() -> None:
        await admin_router._PULL_LOCK.acquire()

    import asyncio

    asyncio.run(hold())
    try:
        items = events(pull(admin, "phi4-mini"))
    finally:
        admin_router._PULL_LOCK.release()
    assert items == [
        {"event": "error", "message": "Ya hay una descarga en curso. Espera a que termine."}
    ]


def test_delete_model_rules(logged_in: Factory, provider: ManagingFake, database: Database) -> None:
    admin = logged_in("admin@example.com", role="admin")
    configured = admin.delete("/api/admin/models?name=qwen2.5:3b", headers=HEADERS)
    assert configured.status_code == 409 and "qwen2.5:3b" in provider.installed
    assert admin.delete("/api/admin/models?name=nada:1b", headers=HEADERS).status_code == 404
    ok = admin.delete("/api/admin/models?name=llama3.2:latest", headers=HEADERS)
    assert ok.json() == {"deleted": True, "model": "llama3.2:latest"}
    assert "llama3.2:latest" not in provider.installed
    assert audit_actions(database)[-1] == "admin.model_delete"
