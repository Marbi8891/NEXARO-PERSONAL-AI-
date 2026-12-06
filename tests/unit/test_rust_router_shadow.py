"""Modo sombra del router Rust: Python decide; Rust solo se compara y se registra sin datos."""

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from ai_gateway import rust_router
from ai_gateway.router import Routing, select_model

INSTALLED = [{"name": "qwen2.5:3b"}, {"name": "qwen2.5-coder:3b"}]
SECRET_MESSAGE = "Corrige este script Python con mi token sk-test-123"


@pytest.fixture(autouse=True)
def _fresh_report_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rust_router, "_unavailable_reported", False)


def test_mismatch_logs_field_names_without_message(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    python = select_model(SECRET_MESSAGE, INSTALLED)
    monkeypatch.setattr(rust_router, "native_available", lambda: True)
    monkeypatch.setattr(
        rust_router,
        "select_model_with_optional_rust",
        lambda *args, **kwargs: Routing(python.task, "qwen2.5:3b", python.reason),
    )

    with caplog.at_level(logging.INFO, logger="nexaro.router.shadow"):
        rust_router.shadow_compare(python, SECRET_MESSAGE, INSTALLED)

    assert "router_shadow_comparison match=False" in caplog.text
    assert "router_shadow_mismatch fields=model python_task=coding" in caplog.text
    assert "sk-test-123" not in caplog.text
    assert "Corrige" not in caplog.text


def test_match_logs_only_the_result(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    python = select_model("hola", INSTALLED)
    monkeypatch.setattr(rust_router, "native_available", lambda: True)
    monkeypatch.setattr(
        rust_router, "select_model_with_optional_rust", lambda *args, **kwargs: python
    )

    with caplog.at_level(logging.INFO, logger="nexaro.router.shadow"):
        rust_router.shadow_compare(python, "hola", INSTALLED)

    assert "router_shadow_comparison match=True" in caplog.text
    assert "router_shadow_mismatch" not in caplog.text


def test_missing_extension_is_reported_once(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    python = select_model("hola", INSTALLED)
    monkeypatch.setattr(rust_router, "native_available", lambda: False)

    with caplog.at_level(logging.INFO, logger="nexaro.router.shadow"):
        for _ in range(3):
            rust_router.shadow_compare(python, "hola", INSTALLED)

    assert caplog.text.count("router_shadow_unavailable") == 1


def test_native_error_never_reaches_the_caller(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Routing:
        raise RuntimeError("native failure with " + SECRET_MESSAGE)

    python = select_model(SECRET_MESSAGE, INSTALLED)
    monkeypatch.setattr(rust_router, "native_available", lambda: True)
    monkeypatch.setattr(rust_router, "select_model_with_optional_rust", boom)

    with caplog.at_level(logging.INFO, logger="nexaro.router.shadow"):
        rust_router.shadow_compare(python, SECRET_MESSAGE, INSTALLED)

    assert "router_shadow_error error_type=RuntimeError" in caplog.text
    assert "sk-test-123" not in caplog.text


@pytest.mark.parametrize("engine, shadow_calls", [("python", 0), ("rust_shadow", 1)])
def test_experiences_use_shadow_only_when_enabled_and_keep_python(
    monkeypatch: pytest.MonkeyPatch, engine: str, shadow_calls: int
) -> None:
    from nexaro_api import assist

    class Provider:
        async def available_models(self) -> dict[str, object]:
            return {"available": True, "models": INSTALLED}

    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        rust_router,
        "shadow_compare",
        lambda routing, message, installed, overrides, *, task=None: calls.append(
            {"task": task, "routing": routing}
        ),
    )
    ctx: Any = SimpleNamespace(
        provider=Provider(),
        personal_ai=SimpleNamespace(router_overrides={}, router_engine=engine, model="x"),
    )

    model, routing = asyncio.run(assist._route(ctx, "router", "Redacta un correo", "writing"))

    assert len(calls) == shadow_calls
    if calls:
        assert calls[0]["task"] == "writing"
    # Python decide siempre: el modo no cambia el resultado.
    assert routing is not None
    assert routing["task"] == "writing"
    assert model == select_model("Redacta un correo", INSTALLED, {}, task="writing").model
