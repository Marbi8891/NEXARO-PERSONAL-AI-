#!/usr/bin/env python3
"""Evaluación conjunta de calidad, rendimiento y recursos de modelos Ollama.

Reutiliza quality_eval.py y ollama_benchmark.py. No cambia modelos, parámetros de producción,
datos de NEXARO ni el router. Las cifras de recursos son None si psutil o el proceso Ollama no
están disponibles; nunca se sustituyen por estimaciones.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import statistics
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
QUALITY = ROOT / "scripts" / "quality_eval.py"
BENCHMARK = ROOT / "scripts" / "ollama_benchmark.py"


def get_json(base_url: str, path: str, timeout: float = 10.0) -> dict[str, Any]:
    with urllib.request.urlopen(  # noqa: S310 - endpoint de Ollama indicado por el operador
        base_url.rstrip("/") + path, timeout=timeout
    ) as response:
        payload = json.load(response)
    if not isinstance(payload, dict):
        raise ValueError(f"Respuesta inesperada de {path}")
    return payload


def installed_models(base_url: str) -> list[str]:
    payload = get_json(base_url, "/api/tags")
    models = payload.get("models")
    if not isinstance(models, list):
        raise ValueError("Ollama no devolvió una lista de modelos en /api/tags")
    return sorted(
        {str(item["name"]) for item in models if isinstance(item, dict) and item.get("name")}
    )


def median(values: list[float | int | None]) -> float | None:
    valid = [float(value) for value in values if isinstance(value, (int, float))]
    return statistics.median(valid) if valid else None


@dataclass
class ResourceSample:
    cpu_percent: float | None = None
    rss_mb: float | None = None


def parse_docker_stats(output: str) -> ResourceSample | None:
    """Parsea «CPU%|uso / límite» de docker stats sin depender del idioma del sistema."""
    parts = output.strip().split("|", maxsplit=1)
    if len(parts) != 2:
        return None
    cpu_match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)%\s*", parts[0])
    memory_match = re.fullmatch(
        r"\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?i?B)\s*",
        parts[1].split("/", maxsplit=1)[0],
        flags=re.IGNORECASE,
    )
    if cpu_match is None or memory_match is None:
        return None
    factors = {
        "b": 1 / (1024 * 1024),
        "kb": 1000 / (1024 * 1024),
        "kib": 1 / 1024,
        "mb": 1 / 1024,
        "mib": 1.0,
        "gb": 1000 / 1024,
        "gib": 1024.0,
        "tb": 1_000_000 / 1024,
        "tib": 1024.0 * 1024,
    }
    unit = memory_match.group(2).lower()
    factor = factors.get(unit)
    if factor is None:
        return None
    return ResourceSample(
        cpu_percent=float(cpu_match.group(1)),
        rss_mb=float(memory_match.group(1)) * factor,
    )


class OllamaResourceMonitor:
    """Muestrea procesos locales con psutil o un contenedor mediante docker stats."""

    def __init__(self, interval: float = 1.0, docker_container: str | None = None) -> None:
        self.interval = interval
        if docker_container and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", docker_container):
            raise ValueError("Nombre de contenedor Docker no válido")
        self.docker_container = docker_container
        self._docker = shutil.which("docker") if docker_container else None
        self.samples: list[ResourceSample] = []
        self.available = False
        self.source: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._psutil = None
        if docker_container:
            self.available = self._docker is not None
            self.source = "docker_container" if self.available else None
        else:
            try:
                import psutil
            except ImportError:
                self._psutil = None
            else:
                self._psutil = psutil
                self.available = True
                self.source = "host_processes"

    def _sample_docker(self) -> None:
        if not self.docker_container:
            return
        try:
            proc = subprocess.run(  # noqa: S603 - CLI fija, argumentos separados y sin shell
                [
                    self._docker or "docker",
                    "stats",
                    "--no-stream",
                    "--format",
                    "{{.CPUPerc}}|{{.MemUsage}}",
                    self.docker_container,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        if proc.returncode == 0:
            sample = parse_docker_stats(proc.stdout)
            if sample is not None:
                self.samples.append(sample)

    def _sample(self) -> None:
        if self.docker_container:
            self._sample_docker()
            return
        if self._psutil is None:
            return
        cpu = 0.0
        rss = 0
        found = False
        for proc in self._psutil.process_iter(["name", "memory_info"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if "ollama" not in name:
                    continue
                found = True
                cpu += proc.cpu_percent(interval=None)
                memory = proc.info.get("memory_info")
                if memory is not None:
                    rss += memory.rss
            except (self._psutil.NoSuchProcess, self._psutil.AccessDenied):
                continue
        if found:
            self.samples.append(ResourceSample(cpu, rss / (1024 * 1024)))

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            self._sample()

    def __enter__(self) -> OllamaResourceMonitor:
        if self.available:
            if self.source == "host_processes":
                self._sample()  # prime cpu_percent counters
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.interval * 2)
        self._sample()

    def summary(self) -> dict[str, Any]:
        if self.docker_container:
            note = (
                f"Docker stats del contenedor {self.docker_container}."
                if self.samples
                else f"Sin muestras de docker stats para {self.docker_container}."
            )
        else:
            note = (
                "CPU agregado de procesos Ollama; RSS agregado de esos procesos."
                if self.samples
                else "Sin muestras: psutil ausente o proceso Ollama no visible."
            )
        return {
            "available": self.available and bool(self.samples),
            "source": self.source,
            "cpu_avg_percent": median([s.cpu_percent for s in self.samples]),
            "cpu_peak_percent": max(
                (s.cpu_percent for s in self.samples if s.cpu_percent is not None),
                default=None,
            ),
            "rss_peak_mb": max(
                (s.rss_mb for s in self.samples if s.rss_mb is not None),
                default=None,
            ),
            "samples": len(self.samples),
            "note": note,
        }


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def quality_summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    passed = sum(
        item.get("error") is None
        and all(check.get("passed", False) for check in item.get("checks", []))
        and bool(item.get("checks"))
        for item in results
    )
    return {
        "cases": len(results),
        "passed": passed,
        "pass_rate": round(passed * 100 / len(results), 1) if results else None,
        "median_latency_ms": median([item.get("total_ms") for item in results]),
        "median_tokens_per_second": median([item.get("tokens_per_second") for item in results]),
        "errors": sum(item.get("error") is not None for item in results),
    }


def benchmark_summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    warm = [item for item in samples if item.get("state") == "caliente" and not item.get("error")]
    cold = [item for item in samples if item.get("state") == "frio" and not item.get("error")]
    return {
        "samples": len(samples),
        "errors": sum(item.get("error") is not None for item in samples),
        "warm_median_total_ms": median([item.get("total_ms") for item in warm]),
        "cold_median_total_ms": median([item.get("total_ms") for item in cold]),
        "warm_median_ttft_ms": median([item.get("ttft_ms") for item in warm]),
        "warm_median_tokens_per_second": median([item.get("tokens_per_second") for item in warm]),
        "cold_median_load_ms": median([item.get("load_ms") for item in cold]),
        "prompt_tokens_median": median([item.get("prompt_tokens") for item in warm]),
        "generated_tokens_median": median([item.get("tokens") for item in warm]),
    }


def fmt(value: float | int | None, digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def render_report(report: dict[str, Any]) -> str:
    lines = [
        "# Evaluación comparativa de modelos NEXARO",
        "",
        f"Endpoint Ollama: `{report['base_url']}`",
        f"Perfil de inferencia: `{report['profile']}`",
        f"Modelos evaluados: {len(report['models'])}",
        "",
        "## Resumen",
        "",
        "| Modelo | Calidad | Latencia calidad ms | tok/s calidad | Total caliente ms | "
        "Primer token / proxy ms | tok/s benchmark | Carga fría ms | CPU media % | RAM pico MB |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in report["models"]:
        quality = item.get("quality", {})
        bench = item.get("benchmark", {})
        resources = item.get("resources", {})
        lines.append(
            f"| {item['model']} "
            f"| {fmt(quality.get('pass_rate'))}% "
            f"({quality.get('passed', 0)}/{quality.get('cases', 0)}) "
            f"| {fmt(quality.get('median_latency_ms'), 0)} "
            f"| {fmt(quality.get('median_tokens_per_second'))} "
            f"| {fmt(bench.get('warm_median_total_ms'), 0)} "
            f"| {fmt(bench.get('warm_median_ttft_ms'), 0)} "
            f"| {fmt(bench.get('warm_median_tokens_per_second'))} "
            f"| {fmt(bench.get('cold_median_load_ms'), 0)} "
            f"| {fmt(resources.get('cpu_avg_percent'))} "
            f"| {fmt(resources.get('rss_peak_mb'), 0)} |"
        )
    lines += [
        "",
        "## Criterios de lectura",
        "",
        "- Calidad: porcentaje de casos aprobados por las reglas deterministas existentes.",
        "- Latencias y tokens/s: medianas de las muestras válidas.",
        "- En perfil «actual», sin streaming, primer token es una aproximación igual al tiempo "
        "total; en «optimizado» se mide el primer fragmento recibido.",
        "- CPU: media agregada de los procesos Ollama visibles durante las pruebas.",
        "- RAM: máximo RSS agregado de esos procesos, no memoria total del equipo.",
        "- «—» significa que no hay una medición disponible; no equivale a cero.",
        "- La evaluación no cambia automáticamente el orden del router.",
        "",
        "## Detalle por modelo",
        "",
    ]
    for item in report["models"]:
        lines += [
            f"### {item['model']}",
            "",
            f"- Casos de calidad: {item.get('quality', {}).get('passed', 0)}/"
            f"{item.get('quality', {}).get('cases', 0)}.",
            f"- Errores de calidad: {item.get('quality', {}).get('errors', 0)}.",
            f"- Errores de benchmark: {item.get('benchmark', {}).get('errors', 0)}.",
            f"- Recursos: {item.get('resources', {}).get('note', 'sin información')}",
        ]
        if item.get("execution_errors"):
            lines.extend(f"- Error de ejecución: {error}" for error in item["execution_errors"])
        lines.append("")
    return "\n".join(lines)


def run_command(command: list[str], timeout: float) -> tuple[int, str]:
    try:
        proc = subprocess.run(  # noqa: S603 - scripts internos, argumentos separados y sin shell
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, f"tiempo máximo superado ({timeout:.0f} s)"
    except OSError as exc:
        return 127, f"no se pudo iniciar el proceso: {type(exc).__name__}: {exc}"
    return proc.returncode, proc.stderr[-4000:]


def evaluate_model(
    model: str,
    *,
    base_url: str,
    output_dir: Path,
    profile: str,
    runs: int,
    scenarios: str,
    only: str | None,
    num_ctx: int,
    timeout: float,
    run_code: bool,
    docker_container: str | None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    quality_path = output_dir / f"{safe_name(model)}-quality.json"
    benchmark_path = output_dir / f"{safe_name(model)}-benchmark.json"
    report_path = output_dir / f"{safe_name(model)}-quality.md"
    quality_command = [
        sys.executable,
        str(QUALITY),
        "--base-url",
        base_url,
        "--models",
        model,
        "--num-ctx",
        str(num_ctx),
        "--timeout",
        str(timeout),
        "--save-answers",
        str(quality_path),
        "--report",
        str(report_path),
    ]
    if only:
        quality_command.extend(["--only", only])
    if run_code:
        quality_command.append("--run-code")
    benchmark_command = [
        sys.executable,
        str(BENCHMARK),
        "--base-url",
        base_url,
        "--model",
        model,
        "--profile",
        profile,
        "--scenarios",
        scenarios,
        "--runs",
        str(runs),
        "--timeout",
        str(timeout),
        "--json",
        str(benchmark_path),
    ]
    errors: list[str] = []
    with OllamaResourceMonitor(docker_container=docker_container) as monitor:
        quality_code, quality_error = run_command(quality_command, timeout * 50)
        if quality_code not in (0, 1):
            errors.append(f"quality_eval.py terminó con código {quality_code}: {quality_error}")
        if not quality_path.exists():
            errors.append("quality_eval.py no generó el JSON de resultados")
        benchmark_code, benchmark_error = run_command(benchmark_command, timeout * 10)
        if benchmark_code not in (0, 1):
            errors.append(
                f"ollama_benchmark.py terminó con código {benchmark_code}: {benchmark_error}"
            )
        if not benchmark_path.exists():
            errors.append("ollama_benchmark.py no generó el JSON de resultados")
    quality_results = load_json(quality_path) if quality_path.exists() else []
    benchmark_results = load_json(benchmark_path) if benchmark_path.exists() else []
    return {
        "model": model,
        "quality": quality_summary(quality_results),
        "benchmark": benchmark_summary(benchmark_results),
        "resources": monitor.summary(),
        "execution_errors": errors,
        "quality_report": str(report_path),
        "quality_json": str(quality_path),
        "benchmark_json": str(benchmark_path),
    }


def safe_name(model: str) -> str:
    return "".join(char if char.isalnum() or char in "-_." else "_" for char in model)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:11434")
    parser.add_argument(
        "--models", help="lista separada por comas; por defecto, todos los instalados"
    )
    parser.add_argument("--profile", choices=("actual", "optimizado"), default="actual")
    parser.add_argument("--runs", type=int, default=3, help="repeticiones calientes del benchmark")
    parser.add_argument("--scenarios", default="corta,programacion,contexto_largo")
    parser.add_argument("--only", help="ids o categorías de calidad separados por comas")
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument(
        "--docker-container", help="mide CPU y RAM con docker stats (p. ej. nexaro-ollama)"
    )
    parser.add_argument(
        "--run-code", action="store_true", help="ejecuta código Python en sandbox Docker"
    )
    parser.add_argument("--output-dir", type=Path, default=Path("eval-results"))
    parser.add_argument("--json", type=Path, help="guarda el resultado comparativo JSON")
    parser.add_argument("--report", type=Path, help="guarda el informe Markdown")
    args = parser.parse_args(argv)
    if args.runs < 1 or args.num_ctx < 1 or args.timeout <= 0:
        parser.error("--runs, --num-ctx y --timeout deben ser positivos")
    try:
        models = (
            [item.strip() for item in args.models.split(",") if item.strip()]
            if args.models
            else installed_models(args.base_url)
        )
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print(f"No se puede obtener el inventario de Ollama: {exc}", file=sys.stderr)
        return 2
    if not models:
        print("Ollama no tiene modelos instalados para evaluar.", file=sys.stderr)
        return 2

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "base_url": args.base_url,
        "profile": args.profile,
        "models": [],
    }
    for model in models:
        print(f"\nEvaluando {model}...", flush=True)
        result = evaluate_model(
            model,
            base_url=args.base_url,
            output_dir=output_dir,
            profile=args.profile,
            runs=args.runs,
            scenarios=args.scenarios,
            only=args.only,
            num_ctx=args.num_ctx,
            timeout=args.timeout,
            run_code=args.run_code,
            docker_container=args.docker_container,
        )
        report["models"].append(result)
        print(
            f"  Calidad: {result['quality']['passed']}/{result['quality']['cases']} · "
            f"Benchmark: {result['benchmark']['samples']} muestras · "
            f"CPU media: {fmt(result['resources']['cpu_avg_percent'])}% · "
            f"RAM pico: {fmt(result['resources']['rss_peak_mb'])} MB",
            flush=True,
        )

    markdown = render_report(report)
    print("\n" + markdown)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(markdown, encoding="utf-8")
    failed = any(
        item["quality"]["cases"] == 0
        or item["quality"]["pass_rate"] is None
        or item["benchmark"]["samples"] == 0
        or item["benchmark"]["errors"] > 0
        or item["execution_errors"]
        for item in report["models"]
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
