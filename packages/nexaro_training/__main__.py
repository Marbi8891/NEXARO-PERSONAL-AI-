"""CLI de administración de datasets y planificación de NEXARO Training."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from nexaro_core.config.settings import get_settings
from nexaro_core.database import Database
from nexaro_training import datasets
from nexaro_training.engine import build_cpu_lora_plan
from nexaro_training.lifecycle import transition_version


def _admin_id(db: Any, email: str) -> str:
    row = db.execute(
        "SELECT id FROM users WHERE lower(email) = lower(?) AND role = 'admin' AND is_active = 1",
        (email,),
    ).fetchone()
    if row is None:
        raise datasets.DatasetError(f"{email} no es un administrador activo")
    return str(row["id"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m nexaro_training")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("datasets", help="lista los datasets")
    create = sub.add_parser("create", help="crea un dataset vacío")
    create.add_argument("--admin", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--area", required=True)
    create.add_argument("--description", default="")
    imp = sub.add_parser("import", help="importa un JSONL como nueva versión")
    imp.add_argument("--admin", required=True)
    imp.add_argument("--dataset", required=True)
    imp.add_argument("--source", required=True)
    imp.add_argument("--file", required=True, type=Path)
    versions = sub.add_parser("versions", help="lista las versiones de un dataset")
    versions.add_argument("--dataset", required=True)
    status = sub.add_parser("set-version-status", help="aprueba, rechaza o archiva una versión")
    status.add_argument("--admin", required=True)
    status.add_argument("--version-id", required=True)
    status.add_argument("--status", required=True, choices=("approved", "rejected", "archived"))
    plan = sub.add_parser("plan", help="valida y genera un plan LoRA CPU; no inicia entrenamiento")
    plan.add_argument("--admin", required=True)
    plan.add_argument("--version-id", required=True)
    plan.add_argument("--base-model", required=True)
    plan.add_argument("--max-steps", type=int, default=100)
    plan.add_argument("--rank", type=int, default=8)
    plan.add_argument("--alpha", type=int, default=16)
    args = parser.parse_args(argv)

    settings = get_settings()
    database = Database(settings.database_path)
    try:
        with database.connect() as db:
            result: Any
            if args.command == "datasets":
                result = datasets.list_datasets(db)
            elif args.command == "versions":
                result = datasets.list_versions(db, args.dataset)
            elif args.command == "create":
                result = datasets.create_dataset(
                    db, name=args.name, area=args.area, description=args.description,
                    user_id=_admin_id(db, args.admin),
                )
            elif args.command == "import":
                result = datasets.import_version(
                    db, root=settings.training_root, dataset=args.dataset,
                    source_id=args.source, path=args.file, user_id=_admin_id(db, args.admin),
                    max_bytes=settings.training_max_import_bytes,
                )
            elif args.command == "set-version-status":
                result = transition_version(
                    db, version_id=args.version_id, target=args.status,
                    user_id=_admin_id(db, args.admin),
                )
            else:
                _admin_id(db, args.admin)
                result = build_cpu_lora_plan(
                    db, dataset_version_id=args.version_id, base_model_id=args.base_model,
                    training_root=settings.training_root,
                    output_root=settings.training_root / "runs",
                    max_steps=args.max_steps, rank=args.rank, alpha=args.alpha,
                ).as_dict()
    except datasets.DatasetNotFoundError as exc:
        print(f"No existe el dataset {exc}", file=sys.stderr)
        return 1
    except datasets.DatasetError as exc:
        print(str(exc), file=sys.stderr)
        for error in exc.errors:
            print(f"  línea {error['line']}: {error['error']}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
