"""Registro de modelos (APEX A3): GET /api/admin/models/registry con el gateway real y un proveedor
de pruebas que imita /api/tags, /api/show y /api/ps (no es una prueba contra Ollama real)."""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ProviderUnavailableError
from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.usage import UsageStore
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.integration.test_model_selection import ListingFake

Factory = Callable[..., TestClient]
URL = "/api/admin/models/registry"


class DescribingFake(ListingFake):
    async def show_model(self, model: str) -> dict[str, Any]:
        if model == "llama3.2:latest":
            raise ProviderUnavailableError("sin respuesta")  # un fallo no tumba el registro
        return {"context_length": 32768, "capabilities": ["completion", "tools"], "family": "qwen2"}

    async def loaded_models(self) -> list[dict[str, Any]]:
        return [{"name": "qwen2.5:3b"}]


@pytest.fixture
def provider() -> DescribingFake:
    return DescribingFake()


@pytest.fixture
def app(settings: Settings, provider: DescribingFake) -> Any:
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    return create_app(settings, chat_provider=gateway)


def test_registry_is_admin_only(client: TestClient, logged_in: Factory) -> None:
    assert client.get(URL).status_code == 401
    assert logged_in("user@example.com").get(URL).status_code == 403


def test_registry_merges_installed_declared_and_measured(
    logged_in: Factory, settings: Settings
) -> None:
    admin = logged_in("admin@example.com", role="admin")
    store = UsageStore(Database(settings.database_path))
    for status, latency in (("ok", 1000.0), ("ok", 3000.0), ("error", None), ("denied", None)):
        store.record(
            user_id=None, provider="fake", model="qwen2.5:3b", status=status, latency_ms=latency
        )
    # Uso de un modelo que ya no está instalado: sigue en el registro, marcado como no instalado.
    store.record(user_id=None, provider="fake", model="viejo:1b", status="ok", latency_ms=500.0)

    body = admin.get(URL, params={"days": 7}).json()
    assert body["days"] == 7 and body["details_available"] is True
    models = {m["name"]: m for m in body["models"]}
    assert set(models) >= {"qwen2.5:3b", "llama3.2:latest", "viejo:1b"}

    qwen = models["qwen2.5:3b"]
    assert qwen["installed"] is True and qwen["configured"] is True and qwen["loaded"] is True
    assert qwen["context_length"] == 32768 and qwen["capabilities"] == ["completion", "tools"]
    [usage] = qwen["usage"]
    assert (usage["requests"], usage["ok"], usage["errors"], usage["denied"]) == (4, 2, 1, 1)
    assert usage["avg_latency_ms"] == 2000.0, "media de las correctas"
    assert usage["latency_samples"] == 2 and usage["tps_samples"] == 0
    assert usage["error_rate"] == 33.3, "los rechazos por política no cuentan como fallo"

    llama = models["llama3.2:latest"]
    assert llama["installed"] is True and llama["usage"] == []
    assert llama["context_length"] is None, "si Ollama no responde, se dice que no se sabe"

    old = models["viejo:1b"]
    assert old["installed"] is False and old["configured"] is False
    assert old["usage"][0]["requests"] == 1


def test_registry_days_are_clamped(logged_in: Factory) -> None:
    admin = logged_in("admin@example.com", role="admin")
    assert admin.get(URL, params={"days": 0}).json()["days"] == 1
    assert admin.get(URL, params={"days": 9999}).json()["days"] == 90


def test_registry_without_provider_details(settings: Settings) -> None:
    from tests.conftest import PASSWORD, login

    gateway = Gateway({"fake": ListingFake()}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    with TestClient(create_app(settings, chat_provider=gateway)) as client:
        from nexaro_core.identity import create_user

        with Database(settings.database_path).connect() as db:
            uid = create_user(db, "root@example.com", PASSWORD, approved=True)
            db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (uid,))
        assert login(client, "root@example.com").status_code == 200
        body = client.get(URL).json()
    assert body["details_available"] is False
    # Sin /api/ps no se sabe si está en memoria: None, no False.
    assert all(m["context_length"] is None and m["loaded"] is None for m in body["models"])


def test_installed_and_loaded_unknown_are_not_false(settings: Settings) -> None:
    """Un proveedor de respaldo que no lista modelos no hace «no instalado» a su modelo, y un
    fallo de /api/ps deja «en memoria» como desconocido."""
    from tests.conftest import PASSWORD, FakeProvider, login

    class BrokenPs(DescribingFake):
        async def loaded_models(self) -> list[dict[str, Any]]:
            raise ProviderUnavailableError("caído")

    gateway = Gateway(
        {"fake": BrokenPs(), "respaldo": FakeProvider()},
        [
            Route("fake", "qwen2.5:3b"),
            Route("respaldo", "otro:7b"),
            Route("fake", "falta:1b"),
            Route("respaldo", "comun:3b"),
            Route("fake", "comun:3b"),
        ],
        GatewayPolicy(),
    )
    with TestClient(create_app(settings, chat_provider=gateway)) as client:
        from nexaro_core.identity import create_user

        with Database(settings.database_path).connect() as db:
            uid = create_user(db, "root@example.com", PASSWORD, approved=True)
            db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (uid,))
        assert login(client, "root@example.com").status_code == 200
        models = {m["name"]: m for m in client.get(URL).json()["models"]}
    assert models["otro:7b"]["installed"] is None, "su proveedor no lista: no se sabe"
    assert models["falta:1b"]["installed"] is False, "su proveedor listó y no está"
    assert models["falta:1b"]["configured"] is True
    assert models["comun:3b"]["installed"] is None, "otra ruta con un proveedor que no lista"
    assert all(m["loaded"] is None for m in models.values())
