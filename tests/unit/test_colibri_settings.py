"""Configuración de Colibrì (ADR-0061): desactivado por defecto, doble activación, URL solo local y
registro en el Gateway por el mismo mecanismo que el resto de proveedores."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from ai_gateway.providers.colibri import ColibriProvider
from ai_gateway.providers.ollama import OllamaProvider
from nexaro_api.gateway import build_gateway
from nexaro_core.config import Settings
from nexaro_core.config.settings import local_base_url_error
from nexaro_core.database import Database


def settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def enabled(**values: Any) -> Settings:
    base: dict[str, Any] = {
        "ai_provider_order": "ollama,colibri",
        "colibri_enabled": True,
        "colibri_model": "glm-5.2-colibri",
    }
    return settings(**{**base, **values})


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("AI_PROVIDER_ORDER", "COLIBRI_ENABLED", "COLIBRI_BASE_URL", "COLIBRI_MODEL",
                 "COLIBRI_API_KEY"):  # fmt: skip
        monkeypatch.delenv(name, raising=False)


def test_colibri_is_off_by_default_and_nexaro_starts_without_it() -> None:
    config = settings()
    assert config.colibri_enabled is False
    assert config.ai_provider_order == ("ollama",)
    assert config.colibri_api_key is None


def test_default_gateway_has_no_colibri(tmp_path: Path) -> None:
    gateway = build_gateway(settings(), Database(tmp_path / "x.db"))
    assert list(gateway._providers) == ["ollama"]
    assert isinstance(gateway._providers["ollama"], OllamaProvider)


def test_listing_colibri_requires_the_explicit_switch() -> None:
    with pytest.raises(ValidationError, match="COLIBRI_ENABLED"):
        settings(ai_provider_order="ollama,colibri", colibri_model="m")


def test_enabling_colibri_alone_changes_nothing() -> None:
    config = settings(colibri_enabled=True)
    assert config.ai_provider_order == ("ollama",)


def test_colibri_requires_its_model_id() -> None:
    with pytest.raises(ValidationError, match="COLIBRI_MODEL"):
        enabled(colibri_model="  ")


def test_remote_url_is_rejected_at_startup() -> None:
    with pytest.raises(ValidationError, match="COLIBRI_BASE_URL"):
        enabled(colibri_base_url="https://llm.example.com")


def test_empty_api_key_means_none() -> None:
    assert enabled(colibri_api_key="  ").colibri_api_key is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8000",
        "http://localhost:8000/",
        "http://[::1]:8000",
        "http://colibri:8000",
        "http://host.docker.internal:8000",
        "http://gpu-box.local:8000",
        "http://10.0.0.5:8000",
        "http://192.168.1.20:8000",
        "http://172.17.0.1:8000",
        "http://100.101.102.103:8000",
        "https://127.0.0.1:8443",
    ],
)
def test_local_urls_are_accepted(url: str) -> None:
    assert local_base_url_error(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com",
        "http://llm.example.com:8000",
        "http://8.8.8.8:8000",
        "http://0.0.0.0:8000",
        "http://224.0.0.1:8000",
        "ftp://127.0.0.1",
        "file:///etc/passwd",
        "http://user:pass@127.0.0.1:8000",
        "http://127.0.0.1:8000/v1",
        "http://127.0.0.1:8000?x=1",
        "http://127.0.0.1:8000#frag",
        "http://127.0.0.1:notaport",
        "127.0.0.1:8000",
        "",
    ],
)
def test_non_local_or_malformed_urls_are_rejected(url: str) -> None:
    assert local_base_url_error(url) is not None


def test_gateway_registers_colibri_through_the_existing_mechanism(tmp_path: Path) -> None:
    config = enabled(colibri_api_key="clave-local", ai_timeout_seconds=600)
    gateway = build_gateway(config, Database(tmp_path / "x.db"))
    provider = gateway._providers["colibri"]
    assert isinstance(provider, ColibriProvider)
    assert [(r.provider, r.model) for r in gateway._routes] == [
        ("ollama", "qwen2.5:3b"),
        ("colibri", "glm-5.2-colibri"),
    ]
    assert provider._http.headers["authorization"] == "Bearer clave-local"
    assert provider._default_timeout == 600  # la política, no un timeout propio
    assert "colibri" not in gateway._cloud


def test_colibri_can_be_the_primary_provider(tmp_path: Path) -> None:
    gateway = build_gateway(
        enabled(ai_provider_order="colibri,ollama"), Database(tmp_path / "x.db")
    )
    assert gateway.name == "colibri" and gateway.model == "glm-5.2-colibri"


def test_colibri_does_not_unlock_the_cloud() -> None:
    with pytest.raises(ValidationError, match="AI_ALLOW_CLOUD"):
        enabled(ai_provider_order="colibri,bedrock")
