"""Trabajos de entrenamiento y servicio trainer sin torch (ADR-TRAIN-004, incremento 5)."""

import json
from pathlib import Path
from typing import Any

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from nexaro_core.identity.service import create_user
from nexaro_trainer import fetch, lora, runner
from nexaro_trainer.__main__ import main as trainer_main
from nexaro_training import datasets, jobs, protocol
from nexaro_training.__main__ import main as cli

AREA = "02_SOFTWARE_ENGINEERING"
BASE = "qwen2.5-1.5b-instruct"


def chat(i: int) -> dict[str, Any]:
    return {
        "messages": [
            {"role": "user", "content": f"pregunta {i}"},
            {"role": "assistant", "content": f"respuesta {i}"},
        ]
    }


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "nexaro.db")
    migrate(db)
    return db


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "training"


@pytest.fixture
def admin(database: Database, root: Path, tmp_path: Path) -> str:
    """Administrador con el dataset «py»: v1 aprobada, v2 en borrador."""
    source = tmp_path / "in.jsonl"
    with database.connect() as db:
        user_id = create_user(db, "admin@x.io", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        datasets.create_dataset(db, name="py", area=AREA, user_id=user_id)
    for version, count in ((1, 40), (2, 20)):
        source.write_text("".join(json.dumps(chat(i)) + "\n" for i in range(version, count)))
        with database.connect() as db:
            datasets.import_version(
                db,
                root=root,
                dataset="py",
                source_id="python-docs",
                path=source,
                user_id=user_id,
                max_bytes=1024 * 1024,
            )
    with database.connect() as db:
        datasets.decide_version(db, dataset="py", version=1, approve=True, user_id=user_id)
    return user_id


def enqueue(database: Database, root: Path, admin: str, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"dataset": "py", "version": 1, "base_model": BASE, "overrides": None}
    with database.connect() as db:
        return jobs.create_job(db, root=root, user_id=admin, **(args | kw))


def fake_train(**kwargs: Any) -> dict[str, Any]:
    out: Path = kwargs["out_dir"]
    out.mkdir(parents=True)
    (out / "adapter_model.safetensors").write_bytes(b"x")
    kwargs["progress"]({"step": 1, "max_steps": 2})
    return {"train_loss": 1.0, "steps": 2, "seen_params": kwargs["params"]["lora_r"]}


# --- encolar ------------------------------------------------------------------------------------


def test_create_job_publishes_the_spec_and_records_it(
    database: Database, root: Path, admin: str
) -> None:
    spec = enqueue(database, root, admin, overrides={"max_steps": "50", "lora_r": 4})
    assert spec["status"] == "queued" and spec["params"]["max_steps"] == 50
    assert spec["params"]["lora_r"] == 4 and spec["params"]["epochs"] == 1  # resto por defecto
    on_disk = json.loads((root / "jobs" / spec["id"] / "job.json").read_text())
    assert on_disk["dataset"]["version"] == 1 and on_disk["base_model"]["id"] == BASE
    assert on_disk["format"] == protocol.JOB_FORMAT
    with database.connect() as db:
        [listed] = jobs.list_jobs(db)
        action = db.execute("SELECT action FROM audit_events ORDER BY id DESC").fetchone()[0]
    assert listed["status"] == "queued" and listed["dataset"] == "py" and listed["version"] == 1
    assert action == "training.job.create"


@pytest.mark.parametrize(
    ("kw", "reason"),
    [
        ({"version": 2}, "no está aprobada"),
        ({"base_model": "python-docs"}, "no es un modelo base"),
        ({"base_model": "gemma3-4b"}, "no está aprobado"),
        ({"base_model": "qwen2.5-3b-instruct"}, "no está aprobado"),  # no comercial
        ({"overrides": {"lora_r": 0}}, "fuera de rango"),
        ({"overrides": {"learning_rate": "x"}}, "no es un número"),
        ({"overrides": {"optimizer": "adam"}}, "desconocido"),
    ],
)
def test_create_job_refuses_invalid_requests(
    database: Database, root: Path, admin: str, kw: dict[str, Any], reason: str
) -> None:
    with pytest.raises(datasets.DatasetError, match=reason):
        enqueue(database, root, admin, **kw)
    assert not (root / "jobs").exists()


def test_create_job_refuses_a_tampered_dataset_file(
    database: Database, root: Path, admin: str
) -> None:
    with database.connect() as db:
        [v1, _] = datasets.list_versions(db, "py")
    with (root / v1["storage_path"]).open("a") as handle:
        handle.write(json.dumps(chat(999)) + "\n")
    with pytest.raises(datasets.DatasetError, match="SHA-256"):
        enqueue(database, root, admin)
    with pytest.raises(datasets.DatasetNotFoundError):
        enqueue(database, root, admin, version=9)


# --- trainer (runner) ---------------------------------------------------------------------------


def test_runner_trains_syncs_and_audits(database: Database, root: Path, admin: str) -> None:
    spec = enqueue(database, root, admin)
    folder = root / "jobs" / spec["id"]
    [result] = runner.run(root, root.parent / "models", train=fake_train, run_all=True)
    assert result["status"] == "succeeded" and result["metrics"]["seen_params"] == 8
    assert (folder / "adapter" / "adapter_model.safetensors").is_file()
    assert runner.run(root, root.parent / "models", train=fake_train, run_all=True) == []
    with database.connect() as db:
        assert jobs.sync_jobs(db, root) == 1
        assert jobs.sync_jobs(db, root) == 0  # idempotente
        [job] = jobs.list_jobs(db)
        actions = [r[0] for r in db.execute("SELECT action FROM audit_events ORDER BY id")]
    assert job["status"] == "succeeded" and job["output_path"] == f"jobs/{spec['id']}/adapter"
    assert job["metrics"]["train_loss"] == 1.0 and job["finished_at"]
    assert actions[-1] == "training.job.succeeded"


def test_failures_end_in_status_and_leave_no_adapter(
    database: Database, root: Path, admin: str
) -> None:
    spec = enqueue(database, root, admin)

    def broken(**kwargs: Any) -> dict[str, Any]:
        kwargs["out_dir"].mkdir(parents=True)
        (kwargs["out_dir"] / "medio.bin").write_bytes(b"x")
        raise RuntimeError("sin memoria")

    [result] = runner.run(root, root.parent / "models", train=broken, run_all=False)
    assert result["status"] == "failed" and result["error"] == "RuntimeError: sin memoria"
    assert not (root / "jobs" / spec["id"] / "adapter").exists()
    with database.connect() as db:
        jobs.sync_jobs(db, root)
        [job] = jobs.list_jobs(db)
    assert job["status"] == "failed" and "sin memoria" in job["error"]


def test_runner_checks_the_dataset_hash_and_the_spec_format(
    database: Database, root: Path, admin: str
) -> None:
    first = enqueue(database, root, admin)
    second = enqueue(database, root, admin)
    spec_path = root / "jobs" / second["id"] / "job.json"
    spec_path.write_text(json.dumps(json.loads(spec_path.read_text()) | {"format": 99}))
    data = root / first["dataset"]["storage_path"]
    original = data.read_bytes()
    data.write_bytes(original + b"\n")
    results = runner.run(root, root.parent / "models", train=fake_train, run_all=True)
    errors = {r["error"] for r in results}
    assert "ProtocolError: El dataset falta o no coincide con su SHA-256" in errors
    assert "ProtocolError: Formato de trabajo no admitido: 99" in errors
    assert all(r["status"] == "failed" for r in results)


def test_progress_is_visible_while_running(database: Database, root: Path, admin: str) -> None:
    spec = enqueue(database, root, admin)
    seen: dict[str, Any] = {}

    def watching(**kwargs: Any) -> dict[str, Any]:
        kwargs["progress"]({"step": 3, "max_steps": 10})
        with database.connect() as db:
            jobs.sync_jobs(db, root)
            seen.update(jobs.list_jobs(db)[0])
        return fake_train(**kwargs)

    runner.run(root, root.parent / "models", train=watching, run_all=True)
    assert seen["status"] == "running" and seen["metrics"]["step"] == 3 and seen["started_at"]
    assert spec["id"] == seen["id"]


def test_claim_is_exclusive(database: Database, root: Path, admin: str) -> None:
    spec = enqueue(database, root, admin)
    folder = root / "jobs" / spec["id"]
    assert runner._claim(folder) is True
    assert runner._claim(folder) is False
    assert runner.pending(root) == []


def test_unreadable_status_is_recorded_as_failed(
    database: Database, root: Path, admin: str
) -> None:
    spec = enqueue(database, root, admin)
    (root / "jobs" / spec["id"] / "status.json").write_text("{roto")
    with database.connect() as db:
        assert jobs.sync_jobs(db, root) == 1
        assert jobs.list_jobs(db)[0]["error"] == "status.json ilegible"


def test_protocol_helpers() -> None:
    with pytest.raises(protocol.ProtocolError, match="no válido"):
        protocol.job_dir(Path("/x"), "../etc")
    assert protocol.params({"max_steps": None})["max_steps"] == 0


# --- CLI de extremo a extremo -------------------------------------------------------------------


def test_cli_train_then_trainer_then_jobs(
    database: Database,
    root: Path,
    admin: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(database.path))
    monkeypatch.setenv("TRAINING_DATA_PATH", str(root))
    base = ["--admin", "admin@x.io", "--dataset", "py", "--version", "1", "--base-model", BASE]
    assert cli(["train", *base, "--param", "max_steps=5"]) == 0
    job_id = json.loads(capsys.readouterr().out)["id"]
    assert cli(["train", *base, "--param", "max_steps"]) == 1
    assert "CLAVE=VALOR" in capsys.readouterr().err

    monkeypatch.setenv("TRAINING_ROOT", str(root))
    monkeypatch.setenv("MODELS_ROOT", str(root.parent / "models"))
    monkeypatch.setattr(lora, "train", fake_train)
    assert trainer_main(["run"]) == 0
    assert "entrenando" in capsys.readouterr().out
    assert trainer_main(["run"]) == 0
    assert "No hay trabajos pendientes" in capsys.readouterr().out

    assert cli(["jobs"]) == 0
    [job] = json.loads(capsys.readouterr().out)
    assert job["id"] == job_id and job["status"] == "succeeded"


# --- descarga de modelos base -------------------------------------------------------------------


def test_fetch_only_downloads_approved_base_models_from_hugging_face(tmp_path: Path) -> None:
    assert fetch.repo_id(BASE) == "Qwen/Qwen2.5-1.5B-Instruct"
    for model, reason in (
        ("qwen2.5-3b-instruct", "no está aprobado"),
        ("python-docs", "no es un modelo base"),
        ("no-existe", "no es un modelo base"),
    ):
        with pytest.raises(fetch.FetchError, match=reason):
            fetch.repo_id(model)
    catalog = {
        "sources": [],
        "base_models": [
            {"id": "x", "kind": "base_model", "status": "approved", "url": "https://x.com/a/b"}
        ],
    }
    with pytest.raises(fetch.FetchError, match="Hugging Face"):
        fetch.repo_id("x", catalog)


def test_fetch_pins_the_revision_and_writes_a_manifest(tmp_path: Path) -> None:
    calls: dict[str, Any] = {}

    def download(**kwargs: Any) -> str:
        calls.update(kwargs)
        target = Path(kwargs["local_dir"])
        target.mkdir(parents=True)
        (target / "config.json").write_text("{}")
        return str(target)

    manifest = fetch.fetch(
        BASE, tmp_path, revision="main", download=download, resolve=lambda repo, rev: "abc123"
    )
    assert calls["revision"] == "abc123" and calls["repo_id"] == "Qwen/Qwen2.5-1.5B-Instruct"
    assert "*.safetensors" in calls["allow_patterns"]
    assert manifest["files"] == ["config.json"] and manifest["revision"] == "abc123"
    saved = json.loads((tmp_path / BASE / fetch.MANIFEST).read_text())
    assert saved["repo"] == "Qwen/Qwen2.5-1.5B-Instruct"


def test_trainer_fetch_cli_reports_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MODELS_ROOT", str(tmp_path))
    assert trainer_main(["fetch", "--base-model", "qwen2.5-3b-instruct"]) == 1
    assert "no está aprobado" in capsys.readouterr().err


# --- codificación (sin torch) -------------------------------------------------------------------


class FakeTokenizer:
    """Plantilla tipo ChatML y un token por carácter: basta para comprobar las máscaras."""

    def apply_chat_template(
        self, messages: list[dict[str, str]], tokenize: bool, add_generation_prompt: bool = False
    ) -> str:
        text = "".join(f"<{m['role']}>{m['content']}</>" for m in messages)
        return text + ("<assistant>" if add_generation_prompt else "")

    def __call__(self, text: str, add_special_tokens: bool) -> dict[str, list[int]]:
        return {"input_ids": [ord(c) for c in text]}


def test_encode_masks_everything_but_the_last_answer() -> None:
    record = {
        "messages": [
            {"role": "user", "content": "hola"},
            {"role": "assistant", "content": "ok"},
        ]
    }
    [example], skipped = lora.encode(FakeTokenizer(), [record], max_len=100)
    prompt = "<user>hola</><assistant>"
    assert skipped == 0
    assert example["labels"][: len(prompt)] == [-100] * len(prompt)
    assert "".join(chr(t) for t in example["labels"][len(prompt) :]) == "ok</>"
    assert len(example["input_ids"]) == len(example["labels"])


def test_encode_skips_records_without_room_for_the_answer() -> None:
    record = chat(1)
    examples, skipped = lora.encode(FakeTokenizer(), [record], max_len=10)
    assert examples == [] and skipped == 1
    [truncated], _ = lora.encode(FakeTokenizer(), [record], max_len=40)
    assert len(truncated["input_ids"]) == 40


def test_model_size_estimate_uses_16_bit_weights(tmp_path: Path) -> None:
    (tmp_path / "model-00001.safetensors").write_bytes(b"\0" * 3000)
    (tmp_path / "model-00002.safetensors").write_bytes(b"\0" * 1000)
    assert lora.model_size_b(tmp_path) == pytest.approx(2000 / 1e9)
