"""Registro de modelos afinados y exportación a GGUF (ADR-TRAIN-005, incremento 6)."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from nexaro_core.identity.service import create_user
from nexaro_trainer import export, runner
from nexaro_training import datasets, jobs, registry
from nexaro_training.__main__ import main as cli
from nexaro_training.ollama import Ollama, OllamaError

AREA = "02_SOFTWARE_ENGINEERING"
BASE, BASE_TAG = "qwen2.5-1.5b-instruct", "qwen2.5:1.5b-instruct"


class FakeOllama:
    """Ollama simulado a nivel HTTP: el cliente real hace las llamadas de verdad."""

    def __init__(self) -> None:
        self.models = {BASE_TAG}
        self.blobs: set[str] = set()
        self.calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        self.calls.append(f"{method} {path}")
        body = json.loads(request.content) if request.content and "blobs" not in path else {}
        if path == "/api/show":
            return httpx.Response(200 if body["model"] in self.models else 404)
        if path.startswith("/api/blobs/"):
            digest = path.rsplit("/", 1)[1]
            if method == "HEAD":
                return httpx.Response(200 if digest in self.blobs else 404)
            data = request.read()
            assert digest == "sha256:" + hashlib.sha256(data).hexdigest()
            self.blobs.add(digest)
            return httpx.Response(201)
        if path == "/api/create":
            assert body["from"] in self.models and body["adapters"]["adapter.gguf"] in self.blobs
            self.models.add(body["model"])
            return httpx.Response(200, json={"status": "success"})
        if path == "/api/delete":
            if body["model"] not in self.models:
                return httpx.Response(404)
            self.models.discard(body["model"])
            return httpx.Response(200)
        return httpx.Response(500)

    def client(self) -> Ollama:
        return Ollama(
            "http://ollama:11434", client=httpx.Client(transport=httpx.MockTransport(self.handler))
        )


@pytest.fixture
def fake() -> FakeOllama:
    return FakeOllama()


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
    source = tmp_path / "in.jsonl"
    source.write_text(
        "".join(
            json.dumps(
                {
                    "messages": [
                        {"role": "user", "content": f"pregunta {i}"},
                        {"role": "assistant", "content": f"respuesta {i}"},
                    ]
                }
            )
            + "\n"
            for i in range(40)
        )
    )
    with database.connect() as db:
        user_id = create_user(db, "admin@x.io", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
        datasets.create_dataset(db, name="Python Tutor", area=AREA, user_id=user_id)
    with database.connect() as db:
        datasets.import_version(
            db,
            root=root,
            dataset="Python Tutor",
            source_id="python-docs",
            path=source,
            user_id=user_id,
            max_bytes=1024 * 1024,
        )
    with database.connect() as db:
        datasets.decide_version(
            db, dataset="Python Tutor", version=1, approve=True, user_id=user_id
        )
    return user_id


def trained_job(
    database: Database,
    root: Path,
    admin: str,
    *,
    loss: tuple[float, float] = (1.0, 2.0),
    with_gguf: bool = True,
) -> str:
    """Encola, «entrena» con funciones falsas y sincroniza. Devuelve el id del trabajo."""
    with database.connect() as db:
        spec = jobs.create_job(
            db,
            root=root,
            dataset="Python Tutor",
            version=1,
            base_model=BASE,
            overrides=None,
            user_id=admin,
        )

    def fake_train(**kwargs: Any) -> dict[str, Any]:
        kwargs["out_dir"].mkdir(parents=True)
        return {"test_loss": loss[0], "base_test_loss": loss[1]}

    def fake_export(adapter: Path, base: Path, out: Path) -> dict[str, Any]:
        if not with_gguf:
            raise RuntimeError("conversor roto")
        data = f"gguf {spec['id']}".encode()
        out.write_bytes(data)
        return {"file": out.name, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": 9}

    runner.run(root, root.parent / "models", train=fake_train, run_all=True, export=fake_export)
    with database.connect() as db:
        jobs.sync_jobs(db, root)
    return str(spec["id"])


def answers(path: Path, rows: dict[str, list[bool]]) -> Path:
    """JSON como el de quality_eval.py --save-answers: un resultado por modelo y caso."""
    out = [
        {
            "model": model,
            "case_id": f"c{i}",
            "category": "python",
            "error": None,
            "checks": [{"name": "ok", "passed": ok, "detail": ""}],
        }
        for model, passed in rows.items()
        for i, ok in enumerate(passed)
    ]
    path.write_text(json.dumps(out))
    return path


def published(database: Database, root: Path, admin: str, fake: FakeOllama, **kw: Any) -> str:
    job = trained_job(database, root, admin, **kw)
    with database.connect() as db:
        model = registry.register(db, root=root, job=job, user_id=admin)
        registry.publish(db, root=root, ollama=fake.client(), model=model["id"], user_id=admin)
    return str(model["name"])


def approved(database: Database, root: Path, admin: str, fake: FakeOllama, tmp_path: Path) -> str:
    name = published(database, root, admin, fake)
    file = answers(
        tmp_path / f"{name.replace('/', '_')}.json", {BASE_TAG: [True, False], name: [True, True]}
    )
    with database.connect() as db:
        registry.evaluate(db, model=name, answers=file, user_id=admin)
        registry.approve(db, model=name, user_id=admin)
    return name


# --- ciclo de vida ------------------------------------------------------------------------------


def test_register_names_the_model_after_the_dataset(
    database: Database, root: Path, admin: str
) -> None:
    job = trained_job(database, root, admin)
    with database.connect() as db:
        model = registry.register(db, root=root, job=job, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="ya está registrado"):
            registry.register(db, root=root, job=job, user_id=admin)
    assert model["name"] == f"nexaro-ft/python-tutor:v1-{job[:8]}"
    assert model["status"] == "registered" and model["base_ollama"] == BASE_TAG
    assert model["gguf_path"] == f"jobs/{job}/adapter.gguf"


def test_publish_uploads_the_adapter_and_creates_it_on_the_base(
    database: Database, root: Path, admin: str, fake: FakeOllama
) -> None:
    name = published(database, root, admin, fake)
    assert name in fake.models and len(fake.blobs) == 1
    assert [c.split()[0] for c in fake.calls] == ["POST", "HEAD", "POST", "POST"]
    with database.connect() as db:
        [model] = registry.list_models(db)
        with pytest.raises(datasets.DatasetError, match="Solo se publica un modelo registrado"):
            registry.publish(db, root=root, ollama=fake.client(), model=name, user_id=admin)
    assert model["status"] == "published" and model["published_at"]


def test_full_lifecycle_with_activation_rollback_and_history(
    database: Database, root: Path, admin: str, fake: FakeOllama, tmp_path: Path
) -> None:
    first = approved(database, root, admin, fake, tmp_path)
    with database.connect() as db:
        registry.activate(db, model=first, user_id=admin)
    second = approved(database, root, admin, fake, tmp_path)
    with database.connect() as db:
        registry.activate(db, model=second, user_id=admin)
        states = {m["name"]: m["status"] for m in registry.list_models(db)}
        assert states == {first: "approved", second: "active"}  # un solo activo por dataset

        result = registry.rollback(db, ollama=fake.client(), dataset="Python Tutor", user_id=admin)
        assert result == {"retired": second, "active": first}
        states = {m["name"]: m["status"] for m in registry.list_models(db)}
        assert states == {first: "active", second: "retired"}
        assert second not in fake.models and first in fake.models

        result = registry.rollback(db, ollama=fake.client(), dataset="Python Tutor", user_id=admin)
        assert result == {"retired": first, "active": None}  # sin anterior: vuelve al base
        with pytest.raises(datasets.DatasetError, match="no tiene modelo activo"):
            registry.rollback(db, ollama=fake.client(), dataset="Python Tutor", user_id=admin)
        steps = [h["action"] for h in registry.history(db, first)]
    assert steps == [
        "training.model.registered",
        "training.model.published",
        "training.model.evaluated",
        "training.model.approved",
        "training.model.active",
        "training.model.approved",
        "training.model.active",
        "training.model.retired",
    ]


# --- puerta de evaluación -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("loss", "candidate", "tolerance", "passed"),
    [
        ((1.0, 2.0), [True, True, False], 0, True),  # mejora la pérdida y no empeora calidad
        ((2.5, 2.0), [True, True, True], 0, False),  # no mejora la pérdida en test
        ((1.0, 2.0), [True, False, False], 0, False),  # regresión en quality_eval
        ((1.0, 2.0), [True, False, False], 1, True),  # tolerada
    ],
)
def test_evaluation_gate(
    database: Database,
    root: Path,
    admin: str,
    fake: FakeOllama,
    tmp_path: Path,
    loss: tuple[float, float],
    candidate: list[bool],
    tolerance: int,
    passed: bool,
) -> None:
    name = published(database, root, admin, fake, loss=loss)
    file = answers(tmp_path / "a.json", {BASE_TAG: [True, True, False], name: candidate})
    with database.connect() as db:
        result = registry.evaluate(db, model=name, answers=file, user_id=admin, tolerance=tolerance)
        assert result["evaluation"]["passed"] is passed
        if passed:
            assert registry.approve(db, model=name, user_id=admin)["status"] == "approved"
        else:
            with pytest.raises(datasets.DatasetError, match="no ha pasado la puerta"):
                registry.approve(db, model=name, user_id=admin)
    if candidate == [True, False, False]:
        assert result["evaluation"]["quality"]["regressions"] == ["c1"]


def test_evaluation_needs_common_cases_and_a_published_model(
    database: Database, root: Path, admin: str, fake: FakeOllama, tmp_path: Path
) -> None:
    name = published(database, root, admin, fake)
    with database.connect() as db:
        with pytest.raises(datasets.DatasetError, match="no tiene casos comunes"):
            registry.evaluate(
                db,
                model=name,
                answers=answers(tmp_path / "a.json", {BASE_TAG: [True]}),
                user_id=admin,
            )
        (tmp_path / "b.json").write_text("{}")
        with pytest.raises(datasets.DatasetError, match="no es una salida"):
            registry.evaluate(db, model=name, answers=tmp_path / "b.json", user_id=admin)
        with pytest.raises(datasets.DatasetError, match="No se puede leer"):
            registry.evaluate(db, model=name, answers=tmp_path / "nada.json", user_id=admin)
        with pytest.raises(datasets.DatasetError, match="no está hecha"):
            registry.approve(db, model=name, user_id=admin)
    job = trained_job(database, root, admin)
    with database.connect() as db:
        fresh = registry.register(db, root=root, job=job, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="Solo se evalúa un modelo publicado"):
            registry.evaluate(db, model=fresh["id"], answers=tmp_path / "a.json", user_id=admin)


# --- errores y retirada -------------------------------------------------------------------------


def test_register_requires_a_successful_job_with_an_intact_gguf(
    database: Database, root: Path, admin: str
) -> None:
    broken = trained_job(database, root, admin, with_gguf=False)
    with database.connect() as db:
        with pytest.raises(datasets.DatasetError, match="no tiene adaptador GGUF"):
            registry.register(db, root=root, job=broken, user_id=admin)
        with pytest.raises(datasets.DatasetNotFoundError):
            registry.register(db, root=root, job="no-existe", user_id=admin)
    job = trained_job(database, root, admin)
    (root / "jobs" / job / "adapter.gguf").write_bytes(b"manipulado")
    with database.connect() as db, pytest.raises(datasets.DatasetError, match="SHA-256"):
        registry.register(db, root=root, job=job, user_id=admin)
    with database.connect() as db:
        spec = jobs.create_job(
            db,
            root=root,
            dataset="Python Tutor",
            version=1,
            base_model=BASE,
            overrides=None,
            user_id=admin,
        )
        with pytest.raises(datasets.DatasetError, match="no ha terminado con éxito"):
            registry.register(db, root=root, job=spec["id"], user_id=admin)


def test_publish_requires_the_base_in_ollama_and_reports_outages(
    database: Database, root: Path, admin: str, fake: FakeOllama
) -> None:
    job = trained_job(database, root, admin)
    fake.models.clear()
    with database.connect() as db:
        model = registry.register(db, root=root, job=job, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="instálalo en Administración"):
            registry.publish(db, root=root, ollama=fake.client(), model=model["id"], user_id=admin)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    offline = Ollama(
        "http://ollama:11434", client=httpx.Client(transport=httpx.MockTransport(down))
    )
    with database.connect() as db, pytest.raises(OllamaError, match="no responde"):
        registry.publish(db, root=root, ollama=offline, model=model["id"], user_id=admin)


def test_reject_and_retire_remove_the_model_from_ollama(
    database: Database, root: Path, admin: str, fake: FakeOllama
) -> None:
    name = published(database, root, admin, fake)
    other = published(database, root, admin, fake)
    with database.connect() as db:
        assert (
            registry.reject(db, ollama=fake.client(), model=name, user_id=admin)["status"]
            == "rejected"
        )
        with pytest.raises(datasets.DatasetError, match="Solo se rechaza"):
            registry.reject(db, ollama=fake.client(), model=name, user_id=admin)
        assert (
            registry.retire(db, ollama=fake.client(), model=other, user_id=admin)["status"]
            == "retired"
        )
        with pytest.raises(datasets.DatasetError, match="ya está «retired»"):
            registry.retire(db, ollama=fake.client(), model=other, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="Solo se activa"):
            registry.activate(db, model=other, user_id=admin)
    assert name not in fake.models and other not in fake.models


def test_ollama_client_reuses_existing_blobs_and_reports_errors(
    tmp_path: Path, fake: FakeOllama
) -> None:
    data = tmp_path / "a.gguf"
    data.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    client = fake.client()
    assert client.push_blob(data, digest) == f"sha256:{digest}"
    calls = len(fake.calls)
    assert client.push_blob(data, digest) == f"sha256:{digest}"
    assert len(fake.calls) == calls + 1  # solo HEAD: ya estaba
    assert client.delete("no-existe") is False
    broken = Ollama(
        "http://x",
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    for call, args in ((broken.has_model, ("m",)), (broken.delete, ("m",))):
        with pytest.raises(OllamaError):
            call(*args)
    with pytest.raises(OllamaError, match="no pudo crear"):
        broken.create("m", "b", "sha256:x")
    with pytest.raises(OllamaError, match="rechazó el fichero"):
        broken.push_blob(data, digest)


# --- exportación a GGUF (trainer) ---------------------------------------------------------------


def test_export_runs_the_converter_and_hashes_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    llama = tmp_path / "llama.cpp"
    llama.mkdir()
    (llama / "convert_lora_to_gguf.py").write_text("# conversor")
    monkeypatch.setenv("LLAMA_CPP_DIR", str(llama))
    seen: dict[str, Any] = {}

    def ok(command: list[str], **kwargs: Any) -> SimpleNamespace:
        seen["command"], seen["timeout"] = command, kwargs["timeout"]
        Path(command[command.index("--outfile") + 1]).write_bytes(b"GGUF")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    out = tmp_path / "adapter.gguf"
    result = export.export_gguf(tmp_path / "adapter", tmp_path / "base", out, run=ok)
    assert result == {
        "file": "adapter.gguf",
        "sha256": hashlib.sha256(b"GGUF").hexdigest(),
        "size_bytes": 4,
    }
    assert seen["command"][-1] == str(tmp_path / "adapter") and "--base" in seen["command"]
    assert seen["timeout"] == export.TIMEOUT_S

    def fails(command: list[str], **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(returncode=1, stdout="", stderr="linea 1\nKeyError: lora_A\n")

    out.unlink()
    with pytest.raises(RuntimeError, match="KeyError: lora_A"):
        export.export_gguf(tmp_path / "adapter", tmp_path / "base", out, run=fails)
    assert not out.exists() and not list(tmp_path.glob(".adapter.gguf*"))
    monkeypatch.setenv("LLAMA_CPP_DIR", str(tmp_path / "no"))
    with pytest.raises(FileNotFoundError, match=r"conversor de llama\.cpp"):
        export.export_gguf(tmp_path / "adapter", tmp_path / "base", out, run=ok)


def test_a_failed_export_keeps_the_job_and_can_be_retried(
    database: Database, root: Path, admin: str
) -> None:
    job = trained_job(database, root, admin, with_gguf=False)
    folder = root / "jobs" / job
    status = json.loads((folder / "status.json").read_text())
    assert status["status"] == "succeeded" and "conversor roto" in status["metrics"]["gguf_error"]
    assert status["metrics"]["test_loss"] == 1.0  # el entrenamiento no se pierde

    def fixed(adapter: Path, base: Path, out: Path) -> dict[str, Any]:
        out.write_bytes(b"ok")
        return {"file": out.name, "sha256": hashlib.sha256(b"ok").hexdigest(), "size_bytes": 2}

    retried = runner.export_job(folder, models_root=root.parent / "models", export=fixed)
    assert "gguf_error" not in retried["metrics"] and retried["metrics"]["test_loss"] == 1.0
    with database.connect() as db:
        db.execute("UPDATE training_jobs SET status = 'running' WHERE id = ?", (job,))
        jobs.sync_jobs(db, root)
        assert registry.register(db, root=root, job=job, user_id=admin)["status"] == "registered"
    (folder / "status.json").write_text(json.dumps({"status": "failed"}))
    with pytest.raises(Exception, match="terminado con éxito"):
        runner.export_job(folder, models_root=root.parent / "models", export=fixed)


# --- CLI ----------------------------------------------------------------------------------------


def test_cli_model_commands(
    database: Database,
    root: Path,
    admin: str,
    fake: FakeOllama,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import nexaro_training.__main__ as module

    monkeypatch.setenv("DATABASE_PATH", str(database.path))
    monkeypatch.setenv("TRAINING_DATA_PATH", str(root))
    monkeypatch.setattr(module, "Ollama", lambda url: fake.client())
    job = trained_job(database, root, admin)
    capsys.readouterr()  # descarta la salida del runner
    who = ["--admin", "admin@x.io"]

    assert cli(["model", "register", *who, "--job", job]) == 0
    name = json.loads(capsys.readouterr().out)["name"]
    assert cli(["model", "publish", *who, "--model", name]) == 0
    capsys.readouterr()
    file = answers(tmp_path / "a.json", {BASE_TAG: [True], name: [True]})
    assert cli(["model", "evaluate", *who, "--model", name, "--answers", str(file)]) == 0
    assert json.loads(capsys.readouterr().out)["evaluation"]["passed"] is True
    for action in ("approve", "activate"):
        assert cli(["model", action, *who, "--model", name]) == 0
    capsys.readouterr()
    assert cli(["model", "list"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["status"] == "active"
    assert cli(["model", "rollback", *who, "--dataset", "Python Tutor"]) == 0
    assert json.loads(capsys.readouterr().out) == {"retired": name, "active": None}
    assert cli(["model", "history", "--model", name]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 6

    second = trained_job(database, root, admin)
    capsys.readouterr()
    assert cli(["model", "register", *who, "--job", second]) == 0
    other = json.loads(capsys.readouterr().out)["name"]
    assert cli(["model", "reject", *who, "--model", other]) == 0
    capsys.readouterr()
    assert cli(["model", "retire", *who, "--model", other]) == 1
    assert "ya está «rejected»" in capsys.readouterr().err

    monkeypatch.setattr(
        module,
        "Ollama",
        lambda url: Ollama(
            url, client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
        ),
    )
    third = trained_job(database, root, admin)
    capsys.readouterr()
    assert cli(["model", "register", *who, "--job", third]) == 0
    third_name = json.loads(capsys.readouterr().out)["name"]
    assert cli(["model", "publish", *who, "--model", third_name]) == 1
    assert "Ollama respondió 500" in capsys.readouterr().err
