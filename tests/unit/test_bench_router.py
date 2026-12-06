"""El benchmark del router es reproducible y funciona con o sin la extensión Rust."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "scripts" / "bench_router.py"


def _load():
    spec = importlib.util.spec_from_file_location("bench_router", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("native_available", [False, True])
def test_benchmark_reports_latency_throughput_and_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, native_available: bool
) -> None:
    if native_available:
        pytest.importorskip("nexaro_router_native")
    else:
        monkeypatch.setitem(sys.modules, "nexaro_router_native", None)
    bench = _load()
    out = tmp_path / "report.json"

    assert bench.main(["--iterations", "100", "--workloads", "short_30", "--json", str(out)]) == 0

    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["environment"]["native_extension"] is native_available
    python = report["simple_router"]["short_30"]["python"]
    for key in ("p50_us", "p95_us", "throughput_per_s", "python_peak_bytes"):
        assert python[key] > 0
    assert python["p50_us"] <= python["p95_us"] <= python["p99_us"]
    assert ("rust_pyo3" in report["simple_router"]["short_30"]) is native_available
    assert ("boundary_floor" in report) is native_available
