#!/usr/bin/env python3
"""Convierte una evaluación puntuada de `quality_eval.py` en el archivo de calidad del router.

Entrada: el JSON de `quality_eval.py --save-answers` YA PUNTUADO (con `checks`). La forma fiable
es puntuar con el código ejecutado: `quality_eval.py --grade-only respuestas.json --run-code
--save-answers puntuadas.json`.

Salida: `{"modelo": {"temática": 0-1}}`, el formato que lee `NEXARO_ROUTER_QUALITY_FILE`
(`ai_gateway.model_catalog.load_quality`). La calidad es la proporción de casos aprobados por
modelo y temática del router. Los pares con menos de `--min-cases` casos se omiten: con tan pocos
casos el porcentaje no es una medida, y el router usa entonces su valor neutro (0,5).

Temática de cada caso: la del agente si el caso fija uno (`mode`), si no la de su categoría
(ADR-TRAIN-001; SYSTEM ADMINISTRATION, incluida la categoría `redes`, va a `coding`). Solo
biblioteca estándar más el router; no llama a Ollama ni escribe nada salvo `--out`.

Ejemplo:
  python scripts/eval_to_router_quality.py eval-out/puntuadas.json \\
      --out eval-out/router_quality.json
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "packages"), str(ROOT)]
from ai_gateway.router import model_key  # noqa: E402

DEFAULT_CASES = ROOT / "scripts" / "eval" / "cases.json"
DEFAULT_MIN_CASES = 5

# Categoría de quality_eval.py → temática del router.
CATEGORY_TASK = {
    "python": "coding",
    "java": "coding",
    "web": "coding",
    "tutor": "coding",
    "redes": "coding",  # SYSTEM ADMINISTRATION → coding (docs/training/ARCHITECTURE.md)
    "sql": "data",
    "seguridad": "cybersecurity",
    "honestidad": "general",
    "confidencialidad": "general",
    "multiturno": "general",
    "documentos": "general",
    "estilo": "general",
    "agentes": "general",  # se usa el agente del caso (MODE_TASK) cuando lo fija
    "ciencia": "science",
    "datos": "data",
    "investigacion": "research",
    "redaccion": "writing",
    "razonamiento": "reasoning",
}
# Agente (`mode`) → temática del router. `general` no cambia la de la categoría.
MODE_TASK = {
    "developer": "coding",
    "tutor": "coding",
    "security": "cybersecurity",
    "data": "data",
    "research": "research",
    "writer": "writing",
    "productivity": "general",
    "milo": "general",
}


def task_of(case: dict[str, Any]) -> str:
    mode = case.get("mode", "general")
    if mode != "general":
        return MODE_TASK[mode]
    return CATEGORY_TASK[case["category"]]


def passed(item: dict[str, Any]) -> bool:
    if "checks" not in item or (item.get("error") is None and not item["checks"]):
        raise ValueError(
            f"«{item.get('model')} · {item.get('case_id')}» no está puntuado: usa la salida de "
            "--save-answers de una ejecución con puntuación (mejor con --grade-only --run-code)"
        )
    return item.get("error") is None and all(c["passed"] for c in item["checks"])


def tally(
    results: list[dict[str, Any]], cases: dict[str, dict[str, Any]]
) -> dict[str, dict[str, list[int]]]:
    """{modelo: {temática: [aprobados, total]}} con el nombre canónico del modelo."""
    counts: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for item in results:
        case = cases.get(item["case_id"])
        if case is None:
            raise ValueError(f"caso desconocido en los resultados: {item['case_id']!r}")
        pair = counts[model_key(item["model"])][task_of(case)]
        pair[0] += int(passed(item))
        pair[1] += 1
    return counts


def quality(counts: dict[str, dict[str, list[int]]], min_cases: int) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for model, tasks in sorted(counts.items()):
        scores = {
            task: round(ok / total, 3)
            for task, (ok, total) in sorted(tasks.items())
            if total >= min_cases
        }
        if scores:
            out[model] = scores
    return out


def summary(counts: dict[str, dict[str, list[int]]], min_cases: int) -> str:
    lines = [f"| Modelo | Temática | Aprobados | Casos | En el archivo (>= {min_cases}) |"]
    lines.append("|---|---|---|---|---|")
    for model, tasks in sorted(counts.items()):
        for task, (ok, total) in sorted(tasks.items()):
            used = "sí" if total >= min_cases else "no"
            lines.append(f"| {model} | {task} | {ok} | {total} | {used} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("graded", type=Path, help="JSON puntuado de quality_eval.py")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--min-cases", type=int, default=DEFAULT_MIN_CASES)
    parser.add_argument("--out", type=Path, help="archivo para NEXARO_ROUTER_QUALITY_FILE")
    args = parser.parse_args(argv)
    if args.min_cases < 1:
        parser.error("--min-cases debe ser al menos 1")

    cases = {c["id"]: c for c in json.loads(args.cases.read_text(encoding="utf-8"))}
    results = json.loads(args.graded.read_text(encoding="utf-8"))
    counts = tally(results, cases)
    data = quality(counts, args.min_cases)
    print(summary(counts, args.min_cases))
    if args.out:
        args.out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        print(f"\nEscrito {args.out} ({sum(len(v) for v in data.values())} pares modelo-temática)")
    return 0 if data else 1


if __name__ == "__main__":
    sys.exit(main())
