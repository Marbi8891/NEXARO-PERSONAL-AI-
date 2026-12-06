"""Inventario del router (ADR-0049): declarado frente a medido, sin inventar lo que no se sabe."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from ai_gateway.errors import ProviderUnavailableError
from ai_gateway.model_catalog import (
    ModelInventory,
    build_profiles,
    describe,
    load_quality,
    parameters_b,
)


@pytest.mark.parametrize(
    ("text", "value"),
    [("3.1B", 3.1), ("770M", 0.77), ("14.8b", 14.8), ("", None), (None, None), ("grande", None)],
)
def test_parameter_size_is_parsed_only_when_reported(text: Any, value: float | None) -> None:
    assert parameters_b(text) == value


def test_profiles_combine_declared_and_measured_data() -> None:
    profiles = build_profiles(
        [
            {"name": "qwen2.5-coder:3b", "parameter_size": "3.1B"},
            {"name": "qwen2.5:3b", "parameter_size": "3.1B"},
            {"name": "mistral:7b", "parameter_size": "7.2B"},
        ],
        default_model="qwen2.5:3b",
        loaded=[{"name": "qwen2.5:3b"}],
        details={"qwen2.5:3b": {"context_length": 32768}, "mistral:7b": {"context_length": 8192}},
        usage=[{"model": "qwen2.5:3b", "avg_tokens_per_second": 7.1, "tps_samples": 4}],
        paused={"qwen2.5-coder:3b"},
    )
    names = [p.name for p in profiles]
    assert names[0] == "qwen2.5:3b"  # el configurado primero
    qwen, coder, mistral = profiles
    assert qwen.loaded is True and coder.loaded is False
    assert qwen.tokens_per_second == 7.1 and coder.tokens_per_second is None
    assert coder.available is False
    assert coder.level("coding") == "specialist" and coder.level("general") == "limited"
    assert mistral.declared is False and mistral.level("coding") == "capable"
    assert mistral.context_window == 8192  # medido por el proveedor
    assert coder.context_window == 32768  # declarado (sin dato medido)


def test_unknown_measurements_stay_unknown() -> None:
    (profile,) = build_profiles([{"name": "qwen2.5:3b"}])
    assert profile.loaded is None and profile.parameters_b is None
    view = describe(profile)
    assert view["measured"]["loaded"] is None and view["declared"]["known"] is True
    assert "Qwen2.5" in view["declared"]["source"]


def test_quality_file_is_validated(tmp_path: Path) -> None:
    good = tmp_path / "q.json"
    good.write_text(json.dumps({"llama3.2:3b": {"writing": 0.8}}), encoding="utf-8")
    assert load_quality(good) == {"llama3.2:3b": {"writing": 0.8}}
    assert load_quality(None) is None
    for bad in ({"m": {"cocina": 0.5}}, {"m": {"writing": 1.5}}, {"m": 3}, [1]):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(ValueError):
            load_quality(path)


class Provider:
    def __init__(self) -> None:
        self.details_calls = 0
        self.down = False

    async def available_models(self) -> dict[str, Any]:
        return {"available": not self.down, "models": [{"name": "qwen2.5:3b"}]}

    async def loaded_models(self) -> list[dict[str, Any]]:
        raise ProviderUnavailableError("sin /api/ps")

    async def model_details(self, names: list[str]) -> dict[str, Any]:
        self.details_calls += 1
        return {n: {"context_length": 4096} for n in names}


def test_inventory_caches_details_and_tolerates_optional_failures() -> None:
    provider = Provider()
    clock = [0.0]
    usage_calls: list[int] = []

    def usage() -> list[dict[str, Any]]:
        usage_calls.append(1)
        return []

    inventory = ModelInventory(provider, usage, clock=lambda: clock[0])
    (profile,) = asyncio.run(inventory.profiles())
    assert profile.loaded is None  # /api/ps falló: no se sabe, no «no cargado»
    assert profile.context_window == 4096
    asyncio.run(inventory.profiles())
    assert provider.details_calls == 1 and len(usage_calls) == 1
    clock[0] = 601
    asyncio.run(inventory.profiles())
    assert provider.details_calls == 2 and len(usage_calls) == 2


def test_provider_down_means_no_candidates() -> None:
    provider = Provider()
    provider.down = True
    assert asyncio.run(ModelInventory(provider).profiles()) == []
