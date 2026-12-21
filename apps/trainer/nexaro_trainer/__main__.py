"""Punto de entrada del servicio `trainer`:

    python -m nexaro_trainer run [--all]       ejecuta trabajos pendientes (sin red)
    python -m nexaro_trainer fetch --base-model ID [--revision R]
                                               descarga un modelo base (con red)
    python -m nexaro_trainer export JOB_ID     repite la exportación a GGUF de un trabajo

Rutas: TRAINING_ROOT (por defecto /training) y MODELS_ROOT (por defecto /models).
"""

import argparse
import json
import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nexaro_trainer")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="ejecuta el trabajo pendiente más antiguo")
    run.add_argument("--all", action="store_true", help="todos los pendientes, uno tras otro")
    fetch = sub.add_parser("fetch", help="descarga un modelo base aprobado")
    fetch.add_argument("--base-model", required=True)
    fetch.add_argument("--revision")
    again = sub.add_parser("export", help="repite la exportación a GGUF de un trabajo terminado")
    again.add_argument("job_id")
    args = parser.parse_args(argv)

    root = Path(os.environ.get("TRAINING_ROOT", "/training"))
    models = Path(os.environ.get("MODELS_ROOT", "/models"))
    if args.command == "fetch":
        from nexaro_trainer.fetch import FetchError
        from nexaro_trainer.fetch import fetch as do_fetch

        try:
            manifest = do_fetch(args.base_model, models, revision=args.revision)
        except FetchError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(manifest, indent=2))
        return 0

    from nexaro_trainer.export import export_gguf
    from nexaro_trainer.lora import train
    from nexaro_trainer.runner import export_job
    from nexaro_trainer.runner import run as do_run
    from nexaro_training import protocol

    if args.command == "export":
        try:
            status = export_job(
                protocol.job_dir(root, args.job_id), models_root=models, export=export_gguf
            )
        except protocol.ProtocolError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(status["metrics"], indent=2))
        return 1 if "gguf_error" in status["metrics"] else 0

    results = do_run(root, models, train=train, run_all=args.all, export=export_gguf)
    if not results:
        print("No hay trabajos pendientes")
    return 1 if any(r["status"] == "failed" for r in results) else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
