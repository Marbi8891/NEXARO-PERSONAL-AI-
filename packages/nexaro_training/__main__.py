"""CLI de administración de datasets, para ejecutar dentro del contenedor del backend:

    python -m nexaro_training datasets
    python -m nexaro_training create  --admin EMAIL --name NOMBRE --area 02_SOFTWARE_ENGINEERING
    python -m nexaro_training import  --admin EMAIL --dataset NOMBRE --source python-docs \
        --file datos.jsonl
    python -m nexaro_training versions --dataset NOMBRE
    python -m nexaro_training approve --admin EMAIL --dataset NOMBRE --version 1
    python -m nexaro_training reject  --admin EMAIL --dataset NOMBRE --version 1
    python -m nexaro_training train   --admin EMAIL --dataset NOMBRE --version 1 \
        --base-model qwen2.5-1.5b-instruct [--param max_steps=50 ...]
    python -m nexaro_training jobs    # sincroniza el estado que deja el trainer y lista
    python -m nexaro_training model list | history --model M
    python -m nexaro_training model register --admin EMAIL --job JOB_ID
    python -m nexaro_training model publish|approve|reject|activate|retire --admin EMAIL --model M
    python -m nexaro_training model evaluate --admin EMAIL --model M --answers respuestas.json
    python -m nexaro_training model rollback --admin EMAIL --dataset NOMBRE

Las operaciones que escriben exigen el correo de un administrador activo (queda en la auditoría).
La API y la vista de Administración llegan en incrementos posteriores (ADR-TRAIN-001 D4).
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from nexaro_core.config.settings import Settings
from nexaro_core.database import Database
from nexaro_training import datasets, jobs, registry
from nexaro_training.ollama import Ollama, OllamaError


def _admin_id(db: Any, email: str) -> str:
    row = db.execute(
        "SELECT id FROM users WHERE lower(email) = lower(?) AND role = 'admin' AND is_active = 1",
        (email,),
    ).fetchone()
    if row is None:
        raise datasets.DatasetError(f"{email} no es un administrador activo")
    return str(row["id"])


def _model_action(args: argparse.Namespace, db: Any, settings: Settings) -> Any:
    if args.action == "list":
        return registry.list_models(db)
    if args.action == "history":
        return registry.history(db, args.model)
    user_id = _admin_id(db, args.admin)
    root = settings.training_root
    ollama = Ollama(settings.ollama_base_url)
    if args.action == "register":
        jobs.sync_jobs(db, root)
        return registry.register(db, root=root, job=args.job, user_id=user_id)
    if args.action == "publish":
        return registry.publish(db, root=root, ollama=ollama, model=args.model, user_id=user_id)
    if args.action == "evaluate":
        return registry.evaluate(
            db, model=args.model, answers=args.answers, user_id=user_id, tolerance=args.tolerance
        )
    if args.action == "approve":
        return registry.approve(db, model=args.model, user_id=user_id)
    if args.action == "activate":
        return registry.activate(db, model=args.model, user_id=user_id)
    if args.action == "rollback":
        return registry.rollback(db, ollama=ollama, dataset=args.dataset, user_id=user_id)
    if args.action == "reject":
        return registry.reject(db, ollama=ollama, model=args.model, user_id=user_id)
    return registry.retire(db, ollama=ollama, model=args.model, user_id=user_id)


def _pair(item: str) -> tuple[str, str]:
    key, sep, value = item.partition("=")
    if not sep or not key:
        raise datasets.DatasetError(f"--param espera CLAVE=VALOR: {item}")
    return key.strip(), value.strip()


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
    train = sub.add_parser("train", help="encola un entrenamiento LoRA (lo ejecuta el trainer)")
    train.add_argument("--admin", required=True)
    train.add_argument("--dataset", required=True)
    train.add_argument("--version", required=True, type=int)
    train.add_argument("--base-model", required=True)
    train.add_argument("--param", action="append", default=[], metavar="CLAVE=VALOR")
    sub.add_parser("jobs", help="sincroniza y lista los trabajos de entrenamiento")
    model = sub.add_parser("model", help="registro de modelos afinados (ADR-TRAIN-005)")
    actions = model.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="lista los modelos afinados")
    actions.add_parser("history", help="historial de un modelo").add_argument(
        "--model", required=True
    )
    register = actions.add_parser("register", help="registra el adaptador de un trabajo")
    register.add_argument("--admin", required=True)
    register.add_argument("--job", required=True)
    for name in ("publish", "approve", "reject", "activate", "retire"):
        action = actions.add_parser(name)
        action.add_argument("--admin", required=True)
        action.add_argument("--model", required=True)
    evaluate = actions.add_parser("evaluate", help="puerta: pérdida en test + quality_eval")
    evaluate.add_argument("--admin", required=True)
    evaluate.add_argument("--model", required=True)
    evaluate.add_argument("--answers", required=True, type=Path)
    evaluate.add_argument("--tolerance", type=int, default=0)
    back = actions.add_parser("rollback", help="vuelve al modelo activo anterior del dataset")
    back.add_argument("--admin", required=True)
    back.add_argument("--dataset", required=True)
    for name, text in (("approve", "aprueba"), ("reject", "rechaza")):
        decide = sub.add_parser(name, help=f"{text} una versión draft")
        decide.add_argument("--admin", required=True)
        decide.add_argument("--dataset", required=True)
        decide.add_argument("--version", required=True, type=int)
    args = parser.parse_args(argv)

    # Sin la caché de get_settings(): cada invocación lee su entorno (main() se llama varias veces
    # en un mismo proceso en las pruebas).
    settings = Settings()
    database = Database(settings.database_path)
    try:
        with database.connect() as db:
            result: Any
            if args.command == "datasets":
                result = datasets.list_datasets(db)
            elif args.command == "versions":
                result = datasets.list_versions(db, args.dataset)
            elif args.command == "model":
                result = _model_action(args, db, settings)
            elif args.command == "jobs":
                jobs.sync_jobs(db, settings.training_root)
                result = jobs.list_jobs(db)
            elif args.command == "train":
                overrides = dict(_pair(item) for item in args.param)
                result = jobs.create_job(
                    db,
                    root=settings.training_root,
                    dataset=args.dataset,
                    version=args.version,
                    base_model=args.base_model,
                    overrides=overrides,
                    user_id=_admin_id(db, args.admin),
                )
            elif args.command in ("approve", "reject"):
                result = datasets.decide_version(
                    db,
                    dataset=args.dataset,
                    version=args.version,
                    approve=args.command == "approve",
                    user_id=_admin_id(db, args.admin),
                )
            elif args.command == "create":
                result = datasets.create_dataset(
                    db,
                    name=args.name,
                    area=args.area,
                    description=args.description,
                    user_id=_admin_id(db, args.admin),
                )
            else:
                result = datasets.import_version(
                    db,
                    root=settings.training_root,
                    dataset=args.dataset,
                    source_id=args.source,
                    path=args.file,
                    user_id=_admin_id(db, args.admin),
                    max_bytes=settings.training_max_import_bytes,
                )
    except datasets.DatasetNotFoundError as exc:
        print(f"No existe el dataset {exc}", file=sys.stderr)
        return 1
    except OllamaError as exc:
        print(str(exc), file=sys.stderr)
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
