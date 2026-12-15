"""Dataset Manager (ADR-TRAIN-001 D1/D5, incremento 3).

Un dataset es un nombre y un área del catálogo; su contenido llega en versiones inmutables. Importar
una versión: comprobar la fuente en el catálogo (aprobada, uso `training`/`eval`, uso comercial
compatible, cubre el área) → leer JSONL línea a línea → normalizar cada registro a `messages`
(system?, user, assistant, … alternados y terminando en assistant) → descartar duplicados exactos →
escribir el JSONL normalizado y su manifiesto en el volumen de entrenamiento → registrar la versión
con su SHA-256. Un contenido idéntico no se importa dos veces.

Formatos de entrada admitidos por línea: `{"messages": [...]}`, `{"instruction", "input"?, "output",
"system"?}` y `{"prompt", "completion" | "response", "system"?}`. Los campos que no son mensajes se
descartan. La detección de datos personales, prompt injection, cuarentena y la división
train/val/test son del incremento 4.
"""

import hashlib
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from nexaro_core.audit.service import record_event
from nexaro_core.database.connection import begin_write
from nexaro_training.catalog import load_catalog, sync_catalog

ROLES = ("system", "user", "assistant")
DATASET_USES = ("training", "eval")
COMMERCIAL_OK = ("yes", "yes_with_conditions")
MAX_RECORDS = 500_000
MAX_LINE_BYTES = 256 * 1024
MAX_RECORD_CHARS = 32_000
MAX_MESSAGES = 64
MAX_REPORTED_ERRORS = 20

_VERSION_COLUMNS = (
    "id, dataset_id, version, source_id, source_license, sha256, records, duplicates, rejected,"
    " size_bytes, storage_path, status, created_at"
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
    return [dict(row) for row in rows]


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


def _write_records(source: Path, out_path: Path) -> dict[str, Any]:
    """Normalize JSONL, quarantining risky records without exposing their contents."""
    from nexaro_training.validation import VALIDATION_VERSION, classify

    seen: set[bytes] = set()
    digest = hashlib.sha256()
    clean_digest = hashlib.sha256()
    records = duplicates = rejected = quarantined = size = total_size = 0
    quarantine_digest = hashlib.sha256()
    errors: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    quarantine_path = out_path.with_name(out_path.name + ".quarantine")
    with (
        source.open("rb") as src,
        out_path.open("xb") as out,
        quarantine_path.open("xb") as quarantine,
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
            data = (
                json.dumps(
                    {"messages": messages},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            ).encode("utf-8")
            key = hashlib.sha256(data).digest()
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            records += 1
            if records > MAX_RECORDS:
                raise DatasetError(f"Más de {MAX_RECORDS} registros: divide el fichero")
            digest.update(data)
            total_size += len(data)
            reasons = classify(messages)
            if reasons:
                quarantine.write(data)
                quarantine_digest.update(data)
                quarantined += 1
                for reason in reasons:
                    reason_counts[reason] = reason_counts.get(reason, 0) + 1
                if len(errors) < MAX_REPORTED_ERRORS:
                    errors.append({"line": number, "error": "cuarentena: " + ", ".join(reasons)})
            else:
                out.write(data)
                clean_digest.update(data)
                size += len(data)
        out.flush()
        quarantine.flush()
        os.fsync(out.fileno())
        os.fsync(quarantine.fileno())
    return {
        "records": records,
        "clean_records": records - quarantined,
        "quarantined": quarantined,
        "quarantine_reasons": reason_counts,
        "validation_version": VALIDATION_VERSION,
        "duplicates": duplicates,
        "rejected": rejected,
        "size_bytes": total_size,
        "clean_size_bytes": size,
        "quarantine_sha256": quarantine_digest.hexdigest(),
        "sha256": digest.hexdigest(),
        "clean_sha256": clean_digest.hexdigest(),
        "errors": errors,
        "quarantine_tmp": str(quarantine_path),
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
    tmp = folder / f".import-{uuid.uuid4().hex}.tmp"
    final: Path | None = None
    manifest_path: Path | None = None
    final_paths: list[Path] = []
    split_tmp_paths = {
        name: folder / f".split-{uuid.uuid4().hex}-{name}.tmp"
        for name in ("train", "validation", "test")
    }
    quarantine_tmp = tmp.with_name(tmp.name + ".quarantine")
    try:
        from nexaro_training.validation import partition_file

        stats = _write_records(path, tmp)
        if stats["records"] == 0:
            raise DatasetError("Ningún registro válido", stats["errors"])
        split_stats = partition_file(tmp, split_tmp_paths)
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
        relative = f"datasets/{row['id']}/v{version:04d}-{stats['sha256'][:12]}.jsonl"
        final = root / relative
        os.replace(tmp, final)
        final_paths.append(final)
        split_paths: dict[str, str] = {}
        for split_name, split_tmp in split_tmp_paths.items():
            split_relative = relative[:-6] + f".{split_name}.jsonl"
            split_final = root / split_relative
            os.replace(split_tmp, split_final)
            final_paths.append(split_final)
            split_paths[split_name] = split_relative
        quarantine_relative: str | None = None
        if stats["quarantined"]:
            quarantine_relative = relative[:-6] + ".quarantine.jsonl"
            quarantine_final = root / quarantine_relative
            os.replace(quarantine_tmp, quarantine_final)
            final_paths.append(quarantine_final)
        version_id = str(uuid.uuid4())
        status = "quarantine" if stats["quarantined"] else "draft"
        manifest = {
            "id": version_id,
            "dataset": {"id": row["id"], "name": row["name"], "area": row["area"]},
            "version": version,
            "format": "messages",
            "source": {"id": source["id"], "license": source["license"]},
            "sha256": stats["sha256"],
            "clean_sha256": stats["clean_sha256"],
            "records": stats["records"],
            "clean_records": stats["clean_records"],
            "quarantined": stats["quarantined"],
            "quarantine_reasons": stats["quarantine_reasons"],
            "duplicates": stats["duplicates"],
            "rejected": stats["rejected"],
            "size_bytes": stats["size_bytes"],
            "clean_size_bytes": stats["clean_size_bytes"],
            "storage_path": relative,
            "validation": {"version": stats["validation_version"]},
            "splits": split_stats | {"paths": split_paths},
            "quarantine": {
                "path": quarantine_relative,
                "count": stats["quarantined"],
                "sha256": stats["quarantine_sha256"],
            },
            "status": status,
        }
        manifest_path = final.with_suffix(".manifest.json")
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        db.execute(
            "INSERT INTO training_dataset_versions (id, dataset_id, version, source_id,"
            " source_license, sha256, records, duplicates, rejected, size_bytes, storage_path,"
            " status, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                stats["size_bytes"],
                relative,
                status,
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
                for k in (
                    "version",
                    "records",
                    "clean_records",
                    "quarantined",
                    "duplicates",
                    "rejected",
                    "status",
                )
            }
            | {"dataset": row["name"], "source": source["id"]},
        )
        return manifest | {"errors": stats["errors"]}
    except BaseException:
        for leftover in [*final_paths, manifest_path, final]:
            if leftover is not None:
                leftover.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
        quarantine_tmp.unlink(missing_ok=True)
        for leftover in split_tmp_paths.values():
            leftover.unlink(missing_ok=True)