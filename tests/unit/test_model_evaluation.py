"""El orquestador agrega resultados existentes sin depender de un Ollama real."""

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

SPEC = importlib.util.spec_from_file_location(
    "model_evaluation", Path(__file__).resolve().parents[2] / "scripts/model_evaluation.py"
)
assert SPEC and SPEC.loader
evaluation = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = evaluation
SPEC.loader.exec_module(evaluation)


class TagsHandler(BaseHTTPRequestHandler):
    payload: ClassVar[dict] = {"models": [{"name": "qwen2.5:3b"}, {"name": "gemma3:4b"}]}

    def log_message(self, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        body = json.dumps(TagsHandler.payload).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def tags_server():
    server = HTTPServer(("127.0.0.1", 0), TagsHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    thread.join()


def test_discovers_installed_models_from_ollama_tags(tags_server: str) -> None:
    assert evaluation.installed_models(tags_server) == ["gemma3:4b", "qwen2.5:3b"]


def test_quality_summary_counts_only_completed_checks() -> None:
    results = [
        {
            "error": None,
            "checks": [{"passed": True}, {"passed": True}],
            "total_ms": 100,
            "tokens_per_second": 10,
        },
        {"error": None, "checks": [{"passed": False}], "total_ms": 300, "tokens_per_second": 20},
        {"error": "timeout", "checks": [], "total_ms": None, "tokens_per_second": None},
    ]
    summary = evaluation.quality_summary(results)
    assert summary == {
        "cases": 3,
        "passed": 1,
        "pass_rate": 33.3,
        "median_latency_ms": 200.0,
        "median_tokens_per_second": 15.0,
        "errors": 1,
    }


def test_benchmark_summary_separates_cold_and_warm_samples() -> None:
    samples = [
        {"state": "frio", "total_ms": 5000, "load_ms": 4000, "error": None},
        {
            "state": "caliente",
            "total_ms": 1000,
            "ttft_ms": 100,
            "tokens_per_second": 12,
            "prompt_tokens": 20,
            "tokens": 50,
            "error": None,
        },
        {
            "state": "caliente",
            "total_ms": 1200,
            "ttft_ms": 120,
            "tokens_per_second": 10,
            "prompt_tokens": 22,
            "tokens": 48,
            "error": None,
        },
        {"state": "caliente", "total_ms": None, "error": "timeout"},
    ]
    summary = evaluation.benchmark_summary(samples)
    assert summary["samples"] == 4 and summary["errors"] == 1
    assert summary["warm_median_total_ms"] == 1100
    assert summary["cold_median_total_ms"] == 5000
    assert summary["warm_median_ttft_ms"] == 110
    assert summary["warm_median_tokens_per_second"] == 11
    assert summary["cold_median_load_ms"] == 4000


def test_report_marks_missing_metrics_as_unavailable() -> None:
    report = {
        "base_url": "http://localhost:11434",
        "profile": "actual",
        "models": [
            {
                "model": "qwen2.5:3b",
                "quality": {"cases": 42, "passed": 34, "pass_rate": 81.0},
                "benchmark": {},
                "resources": {"available": False, "note": "psutil ausente"},
                "execution_errors": [],
            }
        ],
    }
    text = evaluation.render_report(report)
    assert "81.0%" in text
    assert "psutil ausente" in text
    assert "—" in text


def test_parse_docker_stats_converts_memory_to_mib() -> None:
    sample = evaluation.parse_docker_stats("12.50%|1.5GiB / 7.7GiB")
    assert sample is not None
    assert sample.cpu_percent == 12.5
    assert sample.rss_mb == 1536


def test_parse_docker_stats_rejects_unexpected_output() -> None:
    assert evaluation.parse_docker_stats("not docker stats") is None
    assert evaluation.parse_docker_stats("12.5%|unknown / 7.7GiB") is None


def test_safe_model_names_do_not_create_nested_paths() -> None:
    assert evaluation.safe_name("namespace/model:latest") == "namespace_model_latest"


def test_resource_monitor_rejects_docker_container_option_injection() -> None:
    with pytest.raises(ValueError, match="Nombre de contenedor"):
        evaluation.OllamaResourceMonitor(docker_container="--privileged")


def test_resource_monitor_reports_unavailable_without_psutil(monkeypatch) -> None:
    import builtins

    original_import = builtins.__import__

    def without_psutil(name, *args, **kwargs):
        if name == "psutil":
            raise ImportError("not installed")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_psutil)
    monitor = evaluation.OllamaResourceMonitor()
    assert monitor.available is False
    assert monitor.summary()["cpu_avg_percent"] is None


def test_run_command_reports_timeout_without_raising(monkeypatch) -> None:
    def timeout(*args, **kwargs):
        raise evaluation.subprocess.TimeoutExpired(args[0], kwargs["timeout"])

    monkeypatch.setattr(evaluation.subprocess, "run", timeout)
    code, detail = evaluation.run_command(["fake"], 3)
    assert code == 124 and "3 s" in detail
