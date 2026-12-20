"""Dataset Manager (ADR-TRAIN-001 D1/D5, incremento 3).

Un dataset es un nombre y un área del catálogo; su contenido llega en versiones inmutables. Importar
una versión: comprobar la fuente en el catálogo (aprobada, uso `training`/`eval`, uso comercial
compatible, cubre el área) → leer JSONL línea a línea → normalizar cada registro a `messages`
(system?, user, assistant, … alternados y terminando en assistant) → descartar duplicados exactos →
validar (datos personales, secretos, prompt injection: los registros marcados van a cuarentena, no
al entrenamiento) → escribir el JSONL limpio, la cuarentena y el manifiesto en el volumen de
entrenamiento → registrar la versión con su SHA-256 y su reparto train/val/test. Un contenido
limpio idéntico no se importa dos veces. Una versión nace `draft`; solo un administrador la aprueba
o la rechaza, y solo las aprobadas las usará el entrenamiento (ADR-TRAIN-003).

Formatos de entrada admitidos por línea: `{"messages": [...]}`, `{"instruction", "input"?, "output",
"system"?}` y `{"prompt", "completion" | "response", "system"?}`. Los campos que no son mensajes se
descartan.
"""

import hashlib
import json
import os
import sqlite3
import uuid
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from nexaro_core.audit.service import record_event
from nexaro_core.database.connection import begin_write
from nexaro_training.catalog import load_catalog, sync_catalog
from nexaro_training.validation import scan

ROLES = ("system", "user", "assistant")
DATASET_USES = ("training", "eval")
COMMERCIAL_OK = ("yes", "yes_with_conditions")
MAX_RECORDS = 500_000
MAX_LINE_BYTES = 256 * 1024
MAX_RECORD_CHARS = 32_000
MAX_MESSAGES = 64
MAX_REPORTED_ERRORS = 20

# Reparto determinista por el hash de cada registro (ADR-TRAIN-003): un registro cae siempre en el
# mismo conjunto, en cualquier versión y en cualquier máquina.
SPLITS = ("train", "val", "test")
SPLIT_RULE = "sha256(línea)[:8] mod 100: <80 train, <90 val, resto test"

_VERSION_COLUMNS = (
    "id, dataset_id, version, source_id, source_license, sha256, records, duplicates, rejected,"
    " quarantined, train_records, val_records, test_records, validation_json, size_bytes,"
    " storage_path, status, created_at, decided_at"
)


class DatasetError(ValueError):
    """Mensaje apto para el administrador. `errors`: primeras líneas rechazadas."""

    def __init__(self, message: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or []


class DatasetNotFoundError(Exception):
    pass


class RecordError(ValueError):
    pass


# --- normalización ------------------------------------------------------------------------------


def _message(role: str, content: Any) -> dict[str, str]:
    if not isinstance(content, str) or not content.strip():
        raise RecordError(f"mensaje «{role}» vacío o no es texto")
    return {"role": role, "content": content}


def normalize(record: Any) -> list[dict[str, str]]:
    """Devuelve la lista de mensajes del registro o lanza RecordError con el motivo."""
    if not isinstance(record, dict):
        raise RecordError("cada línea debe ser un objeto JSON")
    system = record.get("system")
    if "messages" in record:
        raw = record["messages"]
        if not isinstance(raw, list):
            raise RecordError("«messages» debe ser una lista")
        messages = []
        for item in raw:
            if not isinstance(item, dict) or item.get("role") not in ROLES:
                raise RecordError("rol no válido: se admiten system, user y assistant")
            messages.append(_message(item["role"], item.get("content")))
    elif "instruction" in record and "output" in record:
        instruction = _message("user", record["instruction"])["content"]
        extra = record.get("input")
        if extra is not None and not isinstance(extra, str):
            raise RecordError("«input» no es texto")
        prompt = f"{instruction}\n\n{extra}" if extra and extra.strip() else instruction
        messages = [_message("user", prompt), _message("assistant", record["output"])]
    elif "prompt" in record and ("completion" in record or "response" in record):
        answer = record["completion"] if "completion" in record else record["response"]
        messages = [_message("user", record["prompt"]), _message("assistant", answer)]
    else:
        raise RecordError(
            "formato no reconocido: se espera «messages», «instruction/output»"
            " o «prompt/completion»"
        )
    if system is not None and "messages" not in record:
        messages.insert(0, _message("system", system))

    body = messages[1:] if messages and messages[0]["role"] == "system" else messages
    if len(messages) > MAX_MESSAGES:
        raise RecordError(f"más de {MAX_MESSAGES} mensajes")
    if len(body) < 2:
        raise RecordError("hace falta al menos un turno user y uno assistant")
    for index, message in enumerate(body):
        expected = "user" if index % 2 == 0 else "assistant"
        if message["role"] != expected:
            raise RecordError("los turnos deben alternar user y assistant (system solo al inicio)")
    if body[-1]["role"] != "assistant":
        raise RecordError("el último mensaje debe ser del assistant")
    if sum(len(m["content"]) for m in messages) > MAX_RECORD_CHARS:
        raise RecordError(f"más de {MAX_RECORD_CHARS} caracteres")
    return messages


# --- catálogo y datasets ------------------------------------------------------------------------


def _usable_source(db: sqlite3.Connection, source_id: str, area: str) -> sqlite3.Row:
    sync_catalog(db)
    row: sqlite3.Row | None = db.execute(
        "SELECT id, license, commercial_use, intended_use, status, areas"
        " FROM training_sources WHERE id = ?",
        (source_id,),
    ).fetchone()
    if row is None:
        raise DatasetError(f"La fuente «{source_id}» no está en el catálogo")
    if row["status"] != "approved":
        raise DatasetError(f"La fuente «{source_id}» no está aprobada ({row['status']})")
    if row["intended_use"] not in DATASET_USES:
        raise DatasetError(
            f"La fuente «{source_id}» es de uso «{row['intended_use']}»: no entra en datasets"
        )
    if row["commercial_use"] not in COMMERCIAL_OK:
        raise DatasetError(f"La licencia de «{source_id}» no permite uso comercial")
    if area not in json.loads(row["areas"]):
        raise DatasetError(f"La fuente «{source_id}» no cubre el área {area}")
    return row


def _dataset(db: sqlite3.Connection, ref: str) -> sqlite3.Row:
    """Por id o por nombre exacto."""
    row: sqlite3.Row | None = db.execute(
        "SELECT id, name, area, description, created_at FROM training_datasets"
        " WHERE id = ? OR name = ?",
        (ref, ref),
    ).fetchone()
    if row is None:
        raise DatasetNotFoundError(ref)
    return row


def create_dataset(
    db: sqlite3.Connection, *, name: str, area: str, description: str = "", user_id: str
) -> dict[str, Any]:
    name = " ".join(name.split())
    description = description.strip()
    if not 1 <= len(name) <= 120:
        raise DatasetError("El nombre debe tener entre 1 y 120 caracteres")
    if len(description) > 2000:
        raise DatasetError("La descripción admite como máximo 2000 caracteres")
    if area not in load_catalog()["areas"]:
        raise DatasetError(f"Área desconocida: {area}")
    if db.execute("SELECT 1 FROM training_datasets WHERE name = ?", (name,)).fetchone():
        raise DatasetError(f"Ya existe un dataset llamado «{name}»")
    dataset_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO training_datasets (id, name, area, description, created_by)"
        " VALUES (?, ?, ?, ?, ?)",
        (dataset_id, name, area, description, user_id),
    )
    record_event(
        db,
        "training.dataset.create",
        "success",
        actor_user_id=user_id,
        target_type="training_dataset",
        target_id=dataset_id,
        details={"name": name, "area": area},
    )
    return {"id": dataset_id, "name": name, "area": area, "description": description}


def list_datasets(db: sqlite3.Connection) -> list[dict[str, Any]]:
    """Datasets con su número de versiones y la última (una consulta)."""
    rows = db.execute(
        """
        SELECT d.id, d.name, d.area, d.description, d.created_at,
               COUNT(v.id) AS versions, MAX(v.version) AS latest_version
        FROM training_datasets d
        LEFT JOIN training_dataset_versions v ON v.dataset_id = d.id
        GROUP BY d.id ORDER BY d.name
        """
    ).fetchall()
    return [dict(row) for row in rows]


def list_versions(db: sqlite3.Connection, ref: str) -> list[dict[str, Any]]:
    dataset = _dataset(db, ref)
    rows = db.execute(
        f"SELECT {_VERSION_COLUMNS} FROM training_dataset_versions"  # noqa: S608  # nosec B608
        " WHERE dataset_id = ? ORDER BY version",
        (dataset["id"],),
    ).fetchall()
    versions = []
    for row in rows:
        item = dict(row)
        item["validation"] = json.loads(item.pop("validation_json"))
        versions.append(item)
    return versions


# --- reparto train/val/test ---------------------------------------------------------------------


def split_of(line: bytes) -> str:
    """Conjunto de una línea del JSONL normalizado (con su salto de línea final)."""
    bucket = int.from_bytes(hashlib.sha256(line).digest()[:8], "big") % 100
    return "train" if bucket < 80 else "val" if bucket < 90 else "test"


def iter_split(root: Path, storage_path: str, split: str) -> Iterator[dict[str, Any]]:
    """Registros de un conjunto, leyendo el fichero en streaming (para el `trainer`)."""
    if split not in SPLITS:
        raise ValueError(f"Conjunto desconocido: {split}")
    with (root / storage_path).open("rb") as handle:
        for line in handle:
            if split_of(line) == split:
                record: dict[str, Any] = json.loads(line)
                yield record


# --- importación --------------------------------------------------------------------------------


def _parse(line: bytes) -> list[dict[str, str]]:
    if len(line) > MAX_LINE_BYTES:
        raise RecordError(f"línea de más de {MAX_LINE_BYTES // 1024} KB")
    try:
        record = json.loads(line.decode("utf-8"))
    except UnicodeDecodeError:
        raise RecordError("no es UTF-8") from None
    except json.JSONDecodeError:
        raise RecordError("JSON no válido") from None
    return normalize(record)


def _encode(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _write_records(source: Path, out_path: Path, quarantine_path: Path) -> dict[str, Any]:
    """Normaliza `source`: lo limpio a `out_path`, lo marcado a `quarantine_path` (ambos se crean
    aquí). Devuelve recuentos, reparto, hash del contenido limpio y errores."""
    seen: set[bytes] = set()
    digest = hashlib.sha256()
    records = duplicates = rejected = quarantined = size = 0
    splits: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    errors: list[dict[str, Any]] = []
    with (
        source.open("rb") as src,
        out_path.open("xb") as out,
        quarantine_path.open("xb") as held,
    ):
        for number, line in enumerate(src, start=1):
            if not line.strip():
                continue
            try:
                messages = _parse(line)
            except RecordError as exc:
                rejected += 1
                if len(errors) < MAX_REPORTED_ERRORS:
                    errors.append({"line": number, "error": str(exc)})
                continue
            data = _encode({"messages": messages})
            key = hashlib.sha256(data).digest()
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            findings = scan(messages)
            if findings:
                quarantined += 1
                kinds.update({f["kind"] for f in findings})
                held.write(_encode({"line": number, "findings": findings, "messages": messages}))
                continue
            records += 1
            if records > MAX_RECORDS:
                raise DatasetError(f"Más de {MAX_RECORDS} registros: divide el fichero")
            out.write(data)
            digest.update(data)
            size += len(data)
            splits[split_of(data)] += 1
        for handle in (out, held):
            handle.flush()
            os.fsync(handle.fileno())
    return {
        "records": records,
        "duplicates": duplicates,
        "rejected": rejected,
        "quarantined": quarantined,
        "quarantine_by_kind": dict(sorted(kinds.items())),
        "splits": {name: splits[name] for name in SPLITS},
        "size_bytes": size,
        "sha256": digest.hexdigest(),
        "errors": errors,
    }


def import_version(
    db: sqlite3.Connection,
    *,
    root: Path,
    dataset: str,
    source_id: str,
    path: Path,
    user_id: str,
    max_bytes: int,
) -> dict[str, Any]:
    """Importa `path` (JSONL) como nueva versión `draft` del dataset y devuelve su manifiesto."""
    row = _dataset(db, dataset)
    source = _usable_source(db, source_id, row["area"])
    if not path.is_file():
        raise DatasetError(f"No existe el fichero {path}")
    if path.stat().st_size > max_bytes:
        raise DatasetError(f"El fichero supera {max_bytes // (1024 * 1024)} MB")
    # Confirma la sincronización del catálogo: leer el fichero puede tardar y no debe hacerse
    # con el bloqueo de escritura de SQLite tomado (bloquearía al backend).
    if db.in_transaction:
        db.commit()

    folder = root / "datasets" / row["id"]
    folder.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    tmp = folder / f".import-{token}.tmp"
    tmp_held = folder / f".import-{token}.quarantine.tmp"
    created: list[Path] = []
    try:
        stats = _write_records(path, tmp, tmp_held)
        if stats["records"] == 0:
            reason = "Ningún registro válido"
            if stats["quarantined"]:
                reason = f"Ningún registro limpio: {stats['quarantined']} en cuarentena"
            raise DatasetError(reason, stats["errors"])
        begin_write(db)  # número de versión y comprobación de duplicado sin carreras
        same: sqlite3.Row | None = db.execute(
            "SELECT version FROM training_dataset_versions WHERE dataset_id = ? AND sha256 = ?",
            (row["id"], stats["sha256"]),
        ).fetchone()
        if same is not None:
            raise DatasetError(f"Ese contenido ya es la versión {same['version']} del dataset")
        version = int(
            db.execute(
                "SELECT COALESCE(MAX(version), 0) FROM training_dataset_versions"
                " WHERE dataset_id = ?",
                (row["id"],),
            ).fetchone()[0]
            + 1
        )
        stem = f"datasets/{row['id']}/v{version:04d}-{stats['sha256'][:12]}"
        relative = f"{stem}.jsonl"
        final = root / relative
        os.replace(tmp, final)
        created.append(final)
        quarantine_path = None
        if stats["quarantined"]:
            quarantine_path = f"{stem}.quarantine.jsonl"
            os.replace(tmp_held, root / quarantine_path)
            created.append(root / quarantine_path)
        version_id = str(uuid.uuid4())
        validation = {
            "quarantine_by_kind": stats["quarantine_by_kind"],
            "quarantine_path": quarantine_path,
            "split_rule": SPLIT_RULE,
        }
        manifest = {
            "id": version_id,
            "dataset": {"id": row["id"], "name": row["name"], "area": row["area"]},
            "version": version,
            "format": "messages",
            "source": {"id": source["id"], "license": source["license"]},
            "sha256": stats["sha256"],
            "records": stats["records"],
            "duplicates": stats["duplicates"],
            "rejected": stats["rejected"],
            "quarantined": stats["quarantined"],
            "splits": stats["splits"],
            "size_bytes": stats["size_bytes"],
            "storage_path": relative,
            "status": "draft",
            **validation,
        }
        manifest_path = final.with_suffix(".manifest.json")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        created.append(manifest_path)
        db.execute(
            "INSERT INTO training_dataset_versions (id, dataset_id, version, source_id,"
            " source_license, sha256, records, duplicates, rejected, quarantined, train_records,"
            " val_records, test_records, validation_json, size_bytes, storage_path, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                version_id,
                row["id"],
                version,
                source["id"],
                source["license"],
                stats["sha256"],
                stats["records"],
                stats["duplicates"],
                stats["rejected"],
                stats["quarantined"],
                stats["splits"]["train"],
                stats["splits"]["val"],
                stats["splits"]["test"],
                json.dumps(validation, ensure_ascii=False),
                stats["size_bytes"],
                relative,
                user_id,
            ),
        )
        record_event(
            db,
            "training.dataset.import",
            "success",
            actor_user_id=user_id,
            target_type="training_dataset_version",
            target_id=version_id,
            details={
                k: manifest[k]
                for k in ("version", "records", "duplicates", "rejected", "quarantined")
            }
            | {
                "dataset": row["name"],
                "source": source["id"],
                "quarantine_by_kind": stats["quarantine_by_kind"],
            },
        )
        return manifest | {"errors": stats["errors"]}
    except BaseException:
        for leftover in created:
            leftover.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
        tmp_held.unlink(missing_ok=True)


# --- aprobación ---------------------------------------------------------------------------------


def decide_version(
    db: sqlite3.Connection, *, dataset: str, version: int, approve: bool, user_id: str
) -> dict[str, Any]:
    """Aprueba o rechaza una versión `draft`. Solo las aprobadas entran en un entrenamiento."""
    row = _dataset(db, dataset)
    current: sqlite3.Row | None = db.execute(
        "SELECT id, status, train_records FROM training_dataset_versions"
        " WHERE dataset_id = ? AND version = ?",
        (row["id"], version),
    ).fetchone()
    if current is None:
        raise DatasetNotFoundError(f"{row['name']} v{version}")
    if current["status"] != "draft":
        raise DatasetError(f"La versión {version} ya está «{current['status']}»")
    if approve and current["train_records"] == 0:
        raise DatasetError("Sin registros de entrenamiento: no se puede aprobar")
    status = "approved" if approve else "rejected"
    db.execute(
        "UPDATE training_dataset_versions SET status = ?, decided_by = ?,"
        " decided_at = CURRENT_TIMESTAMP WHERE id = ? AND status = 'draft'",
        (status, user_id, current["id"]),
    )
    record_event(
        db,
        f"training.dataset.{'approve' if approve else 'reject'}",
        "success",
        actor_user_id=user_id,
        target_type="training_dataset_version",
        target_id=current["id"],
        details={"dataset": row["name"], "version": version},
    )
    return {"dataset": row["name"], "version": version, "status": status}
