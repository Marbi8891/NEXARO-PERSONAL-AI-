"""Dataset Manager de NEXARO Training (ADR-TRAIN-001, incremento 3)."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database
from nexaro_core.identity.service import create_user
from nexaro_training import catalog, datasets
from nexaro_training.__main__ import main

AREA = "02_SOFTWARE_ENGINEERING"
MB = 1024 * 1024


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "nexaro.db"
    migrate(Database(path))
    return path


@pytest.fixture
def database(db_path: Path) -> Database:
    return Database(db_path)


@pytest.fixture
def admin(database: Database) -> str:
    with database.connect() as db:
        user_id = create_user(db, "admin@x.io", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user_id,))
    return user_id


def jsonl(path: Path, *lines: Any) -> Path:
    path.write_text(
        "".join(
            (x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)) + "\n" for x in lines
        ),
        encoding="utf-8",
    )
    return path


def chat(q: str, a: str) -> dict[str, Any]:
    return {"messages": [{"role": "user", "content": q}, {"role": "assistant", "content": a}]}


def do_import(database: Database, root: Path, admin: str, path: Path, **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"dataset": "py", "source_id": "python-docs", "max_bytes": MB} | kw
    with database.connect() as db:
        return datasets.import_version(db, root=root, path=path, user_id=admin, **args)


def actions(database: Database) -> list[str]:
    with database.connect() as db:
        return [r["action"] for r in db.execute("SELECT action FROM audit_events ORDER BY id")]


@pytest.fixture
def dataset(database: Database, admin: str) -> str:
    with database.connect() as db:
        return str(datasets.create_dataset(db, name="py", area=AREA, user_id=admin)["id"])


# --- normalización ------------------------------------------------------------------------------


def test_normalize_accepts_the_three_formats() -> None:
    assert datasets.normalize(chat("a", "b")) == chat("a", "b")["messages"]
    assert datasets.normalize(
        {"system": "s", "instruction": "haz", "input": "esto", "output": "hecho", "otro": 1}
    ) == [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "haz\n\nesto"},
        {"role": "assistant", "content": "hecho"},
    ]
    assert datasets.normalize({"instruction": "haz", "input": "", "output": "ok"})[0] == {
        "role": "user",
        "content": "haz",
    }
    assert datasets.normalize({"prompt": "p", "response": "r"})[1]["content"] == "r"
    assert datasets.normalize({"prompt": "p", "completion": "c"})[1]["content"] == "c"


def test_normalize_keeps_content_exactly() -> None:
    code = "def f():\n    return 1\n"
    assert datasets.normalize(chat("  x", code))[1]["content"] == code


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ([1], "objeto JSON"),
        ({"foo": 1}, "formato no reconocido"),
        ({"messages": "x"}, "debe ser una lista"),
        ({"messages": [{"role": "tool", "content": "x"}]}, "rol no válido"),
        ({"messages": [{"role": "user", "content": " "}]}, "vacío"),
        ({"messages": [{"role": "user", "content": "a"}]}, "al menos un turno"),
        (
            {"messages": [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]},
            "alternar",
        ),
        (
            {
                "messages": [
                    {"role": "user", "content": "a"},
                    {"role": "assistant", "content": "b"},
                    {"role": "system", "content": "c"},
                ]
            },
            "alternar",
        ),
        (
            {
                "messages": [
                    {"role": "user", "content": "a"},
                    {"role": "assistant", "content": "b"},
                    {"role": "user", "content": "c"},
                ]
            },
            "último mensaje",
        ),
        ({"instruction": "a", "input": 3, "output": "b"}, "«input» no es texto"),
        ({"prompt": "a", "response": None}, "vacío"),
        (chat("a", "b" * datasets.MAX_RECORD_CHARS), "caracteres"),
    ],
)
def test_normalize_rejects_invalid_records(record: Any, reason: str) -> None:
    with pytest.raises(datasets.RecordError, match=reason):
        datasets.normalize(record)


# --- catálogo -----------------------------------------------------------------------------------


def test_sync_catalog_mirrors_the_json_and_quarantines_removed_entries(database: Database) -> None:
    data = catalog.load_catalog()
    with database.connect() as db:
        assert catalog.sync_catalog(db, data) == len(catalog.entries(data))
        assert catalog.sync_catalog(db, data) == len(catalog.entries(data))  # idempotente
        reduced = data | {"sources": [s for s in data["sources"] if s["id"] != "rust-book"]}
        catalog.sync_catalog(db, reduced)
        status = dict(db.execute("SELECT id, status FROM training_sources").fetchall())
        assert status["rust-book"] == "quarantine"
        assert status["python-docs"] == "approved"
        catalog.sync_catalog(db, data)
        row = db.execute("SELECT status FROM training_sources WHERE id = 'rust-book'").fetchone()
        assert row[0] == "approved"


# --- datasets -----------------------------------------------------------------------------------


def test_create_dataset_validates_and_audits(database: Database, admin: str) -> None:
    with database.connect() as db:
        created = datasets.create_dataset(db, name="  Python   tutor ", area=AREA, user_id=admin)
        assert created["name"] == "Python tutor"
        with pytest.raises(datasets.DatasetError, match="Ya existe"):
            datasets.create_dataset(db, name="Python tutor", area=AREA, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="Área desconocida"):
            datasets.create_dataset(db, name="x", area="99_NADA", user_id=admin)
        with pytest.raises(datasets.DatasetError, match="entre 1 y 120"):
            datasets.create_dataset(db, name=" ", area=AREA, user_id=admin)
        with pytest.raises(datasets.DatasetError, match="2000"):
            datasets.create_dataset(db, name="y", area=AREA, description="d" * 2001, user_id=admin)
    assert actions(database) == ["training.dataset.create"]


def test_import_normalizes_deduplicates_and_records_the_version(
    database: Database, admin: str, dataset: str, tmp_path: Path
) -> None:
    root = tmp_path / "training"
    source = jsonl(
        tmp_path / "in.jsonl",
        chat("¿Qué es una lista?", "Una secuencia mutable."),
        "",
        {"instruction": "Suma", "input": "1 y 2", "output": "3"},
        chat("¿Qué es una lista?", "Una secuencia mutable."),  # duplicado exacto
        "{no es json",
        {"messages": [{"role": "user", "content": "solo pregunta"}]},
    )
    result = do_import(database, root, admin, source)

    assert (result["version"], result["records"], result["duplicates"], result["rejected"]) == (
        1,
        2,
        1,
        2,
    )
    assert [e["line"] for e in result["errors"]] == [5, 6]
    assert result["errors"][0]["error"] == "JSON no válido"
    data_file = root / result["storage_path"]
    content = data_file.read_bytes()
    assert hashlib.sha256(content).hexdigest() == result["sha256"]
    assert result["size_bytes"] == len(content)
    lines = [json.loads(x) for x in content.decode().splitlines()]
    assert lines[1]["messages"][0] == {"role": "user", "content": "Suma\n\n1 y 2"}
    manifest = json.loads(data_file.with_suffix(".manifest.json").read_text())
    assert manifest["source"] == {"id": "python-docs", "license": manifest["source"]["license"]}
    assert manifest["status"] == "draft" and "errors" not in manifest
    assert [p.name for p in data_file.parent.iterdir() if p.name.startswith(".")] == []

    with database.connect() as db:
        [row] = datasets.list_versions(db, "py")
        assert row["sha256"] == result["sha256"] and row["status"] == "draft"
        assert row["source_license"] == manifest["source"]["license"]
        [summary] = datasets.list_datasets(db)
        assert (summary["versions"], summary["latest_version"]) == (1, 1)
    assert actions(database)[-1] == "training.dataset.import"


def test_new_content_is_a_new_version_and_identical_content_is_refused(
    database: Database, admin: str, dataset: str, tmp_path: Path
) -> None:
    root = tmp_path / "training"
    first = do_import(database, root, admin, jsonl(tmp_path / "a.jsonl", chat("a", "b")))
    second = do_import(database, root, admin, jsonl(tmp_path / "b.jsonl", chat("c", "d")))
    assert (first["version"], second["version"]) == (1, 2)
    # mismo contenido normalizado aunque cambie el formato de entrada
    same = jsonl(tmp_path / "c.jsonl", {"prompt": "a", "response": "b"})
    with pytest.raises(datasets.DatasetError, match="ya es la versión 1"):
        do_import(database, root, admin, same)
    files = sorted(p.name for p in (root / "datasets" / dataset).iterdir())
    assert len(files) == 10  # cada versión: JSONL limpio, 3 splits y manifiesto
    with database.connect() as db:
        assert [v["version"] for v in datasets.list_versions(db, dataset)] == [1, 2]


def test_file_without_valid_records_leaves_nothing(
    database: Database, admin: str, dataset: str, tmp_path: Path
) -> None:
    root = tmp_path / "training"
    bad = jsonl(tmp_path / "bad.jsonl", "[]", b"\xff".decode("latin-1"), {"x": 1})
    (tmp_path / "bin.jsonl").write_bytes(b"\xff\xfe\n")
    with pytest.raises(datasets.DatasetError, match="Ningún registro válido") as info:
        do_import(database, root, admin, bad)
    assert len(info.value.errors) == 3
    with pytest.raises(datasets.DatasetError) as binary:
        do_import(database, root, admin, tmp_path / "bin.jsonl")
    assert binary.value.errors[0]["error"] == "no es UTF-8"
    assert list((root / "datasets" / dataset).iterdir()) == []


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("no-existe", "no está en el catálogo"),
        ("linux-docs", "no está aprobada"),  # cuarentena
        ("securecode", "no está aprobada"),  # rechazada: no comercial
        ("mitre-attack", "uso «rag»"),  # ADR-TRAIN-001 D3: a Knowledge, no a los pesos
        ("qwen2.5-7b-instruct", "uso «base_model»"),
        ("docker-docs", None),  # aprobada y cubre el área
    ],
)
def test_source_gate(
    database: Database,
    admin: str,
    dataset: str,
    tmp_path: Path,
    source: str,
    reason: str | None,
) -> None:
    path = jsonl(tmp_path / "x.jsonl", chat("a", "b"))
    if reason is None:
        assert do_import(database, tmp_path / "t", admin, path, source_id=source)["version"] == 1
        return
    with pytest.raises(datasets.DatasetError, match=reason):
        do_import(database, tmp_path / "t", admin, path, source_id=source)


def test_source_must_cover_the_dataset_area(database: Database, admin: str, tmp_path: Path) -> None:
    with database.connect() as db:
        datasets.create_dataset(db, name="datos", area="05_DATA_ANALYSIS", user_id=admin)
    path = jsonl(tmp_path / "x.jsonl", chat("a", "b"))
    with pytest.raises(datasets.DatasetError, match="no cubre el área"):
        do_import(database, tmp_path / "t", admin, path, dataset="datos", source_id="rust-book")
    assert do_import(database, tmp_path / "t", admin, path, dataset="datos")["version"] == 1


def test_limits_and_missing_inputs(
    database: Database, admin: str, dataset: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "training"
    path = jsonl(tmp_path / "x.jsonl", chat("a", "b"), chat("c", "d"))
    with pytest.raises(datasets.DatasetError, match="supera"):
        do_import(database, root, admin, path, max_bytes=10)
    with pytest.raises(datasets.DatasetError, match="No existe el fichero"):
        do_import(database, root, admin, tmp_path / "nada.jsonl")
    with pytest.raises(datasets.DatasetNotFoundError):
        do_import(database, root, admin, path, dataset="otro")
    monkeypatch.setattr(datasets, "MAX_RECORDS", 1)
    with pytest.raises(datasets.DatasetError, match="Más de 1 registros"):
        do_import(database, root, admin, path)
    monkeypatch.setattr(datasets, "MAX_LINE_BYTES", 10)
    with pytest.raises(datasets.DatasetError) as info:
        do_import(database, root, admin, path)
    assert "línea de más de" in info.value.errors[0]["error"]
    assert list((root / "datasets" / dataset).iterdir()) == []


def test_create_and_import_in_the_same_connection(
    database: Database, admin: str, tmp_path: Path
) -> None:
    """La sincronización del catálogo y el alta se confirman antes de leer el fichero."""
    path = jsonl(tmp_path / "x.jsonl", chat("a", "b"))
    with database.connect() as db:
        datasets.create_dataset(db, name="py", area=AREA, user_id=admin)
        result = datasets.import_version(
            db,
            root=tmp_path / "t",
            dataset="py",
            source_id="python-docs",
            path=path,
            user_id=admin,
            max_bytes=MB,
        )
    assert result["version"] == 1


# --- CLI ----------------------------------------------------------------------------------------


def test_cli_end_to_end(
    db_path: Path,
    admin: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("TRAINING_DATA_PATH", str(tmp_path / "vol"))
    path = jsonl(tmp_path / "x.jsonl", chat("a", "b"))

    assert main(["create", "--admin", "ADMIN@x.io", "--name", "py", "--area", AREA]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "py"
    common = ["--dataset", "py", "--source", "python-docs", "--file", str(path)]
    assert main(["import", "--admin", "admin@x.io", *common]) == 0
    imported = json.loads(capsys.readouterr().out)
    assert (tmp_path / "vol" / imported["storage_path"]).is_file()
    assert main(["versions", "--dataset", "py"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["sha256"] == imported["sha256"]
    assert main(["datasets"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["versions"] == 1

    assert main(["import", "--admin", "admin@x.io", *common]) == 1  # mismo contenido
    assert "ya es la versión 1" in capsys.readouterr().err
    assert main(["versions", "--dataset", "nada"]) == 1
    assert "No existe el dataset" in capsys.readouterr().err
    bad = jsonl(tmp_path / "bad.jsonl", "{")
    assert main(["import", "--admin", "admin@x.io", *common[:4], "--file", str(bad)]) == 1
    assert "línea 1: JSON no válido" in capsys.readouterr().err


def test_cli_requires_an_active_admin(
    db_path: Path,
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    with database.connect() as db:
        create_user(db, "user@x.io", "una clave larga y segura", approved=True)
        inactive = create_user(db, "old@x.io", "una clave larga y segura", approved=True)
        db.execute("UPDATE users SET role = 'admin', is_active = 0 WHERE id = ?", (inactive,))
    for email in ("user@x.io", "old@x.io", "nadie@x.io"):
        assert main(["create", "--admin", email, "--name", "py", "--area", AREA]) == 1
        assert "no es un administrador activo" in capsys.readouterr().err
    with database.connect() as db:
        assert datasets.list_datasets(db) == []
