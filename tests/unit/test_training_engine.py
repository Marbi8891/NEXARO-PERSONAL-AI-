"""Pruebas del ciclo de aprobación y del planificador CPU LoRA."""

import json
from pathlib import Path

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from nexaro_core.identity.service import create_user
from nexaro_training import datasets
from nexaro_training.engine import build_cpu_lora_plan
from nexaro_training.lifecycle import transition_version

AREA = "02_SOFTWARE_ENGINEERING"


@pytest.fixture
def setup_training(tmp_path: Path) -> tuple[Database, str, Path, str]:
    database = Database(tmp_path / "nexaro.db")
    migrate(database)
    with database.connect() as db:
        user_id = create_user(db, "admin@example.test", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        dataset = datasets.create_dataset(db, name="python-training", area=AREA, user_id=user_id)
    root = tmp_path / "training"
    root.mkdir()
    source = tmp_path / "input.jsonl"
    source.write_text(
        json.dumps(
            {
                "prompt": "Explica una función de Python",
                "completion": "Una función agrupa instrucciones.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    with database.connect() as db:
        imported = datasets.import_version(
            db, root=root, dataset=dataset["id"], source_id="python-docs",
            path=source, user_id=user_id, max_bytes=1024 * 1024,
        )
    return database, user_id, root, imported["id"]


def test_version_lifecycle_approves_clean_draft_and_archives(
    setup_training: tuple[Database, str, Path, str],
) -> None:
    database, user_id, _, version_id = setup_training
    with database.connect() as db:
        approved = transition_version(db, version_id=version_id, target="approved", user_id=user_id)
        assert approved["status"] == "approved"
        archived = transition_version(db, version_id=version_id, target="archived", user_id=user_id)
        assert archived["status"] == "archived"


def test_quarantined_version_cannot_be_approved(tmp_path: Path) -> None:
    database = Database(tmp_path / "quarantine.db")
    migrate(database)
    with database.connect() as db:
        user_id = create_user(db, "admin@example.test", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        dataset = datasets.create_dataset(db, name="quarantine", area=AREA, user_id=user_id)
    root = tmp_path / "training"
    source = tmp_path / "pii.jsonl"
    source.write_text(
        json.dumps({"prompt": "Contacta test@example.com", "completion": "No."}) + "\n",
        encoding="utf-8",
    )
    with database.connect() as db:
        imported = datasets.import_version(
            db, root=root, dataset=dataset["id"], source_id="python-docs",
            path=source, user_id=user_id, max_bytes=1024 * 1024,
        )
        assert imported["status"] == "quarantine"
        with pytest.raises(datasets.DatasetError, match="Transición no permitida"):
            transition_version(db, version_id=imported["id"], target="approved", user_id=user_id)


def test_cpu_plan_only_accepts_approved_small_model_and_dataset(
    setup_training: tuple[Database, str, Path, str], tmp_path: Path
) -> None:
    database, user_id, root, version_id = setup_training
    with database.connect() as db:
        transition_version(db, version_id=version_id, target="approved", user_id=user_id)
        plan = build_cpu_lora_plan(
            db, dataset_version_id=version_id, base_model_id="qwen2.5-1.5b-instruct",
            training_root=root, output_root=tmp_path / "artifacts",
        )
        assert plan.device == "cpu"
        assert plan.method == "lora"
        assert plan.base_model_license == "Apache-2.0"
        assert Path(plan.train_file).is_file()
        assert Path(plan.validation_file).is_file()
        with pytest.raises(datasets.DatasetError, match=r"solo admite qwen2\.5-1\.5b-instruct"):
            build_cpu_lora_plan(
                db, dataset_version_id=version_id, base_model_id="qwen2.5-3b-instruct",
                training_root=root, output_root=tmp_path / "artifacts",
            )
        Path(plan.train_file).write_text("{}\\n", encoding="utf-8")
        with pytest.raises(datasets.DatasetError, match="split train"):
            build_cpu_lora_plan(
                db, dataset_version_id=version_id, base_model_id="qwen2.5-1.5b-instruct",
                training_root=root, output_root=tmp_path / "artifacts",
            )


def test_plan_rejects_unapproved_dataset(
    setup_training: tuple[Database, str, Path, str], tmp_path: Path
) -> None:
    database, _, root, version_id = setup_training
    with database.connect() as db, pytest.raises(
        datasets.DatasetError, match="debe estar approved"
    ):
        build_cpu_lora_plan(
                db, dataset_version_id=version_id, base_model_id="qwen2.5-1.5b-instruct",
                training_root=root, output_root=tmp_path / "artifacts",
            )
