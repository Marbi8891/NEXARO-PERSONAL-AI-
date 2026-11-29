"""Almacenamiento común de archivos de NEXARO (ADR-0030).

Un único servicio para todas las experiencias: Data Lab, Writing, proyectos, Conocimiento y, más
adelante, chat, agentes y Workspace. No conoce HTTP.

- Cada archivo es de un usuario; lo ajeno no existe (FileNotFoundError, el router responde 404).
- El contenido se guarda una vez por SHA-256 (`file_blobs`); las entradas (`files`) apuntan a él.
  La cuota cuenta el tamaño de cada entrada del usuario, aunque el contenido esté compartido: así
  es predecible y no revela si otro usuario tiene el mismo archivo.
- Solo tipos que alguna experiencia sabe tratar, y se comprueba el contenido, no solo el nombre.
"""

import hashlib
import re
import sqlite3
import unicodedata
import uuid
from typing import Any

MAX_FILES_PER_USER = 1000
MAX_NAME = 200

# Tipo MIME → categoría. «data»: lo abre Data Lab; «document»: texto o PDF.
TYPES: dict[str, str] = {
    "text/csv": "data",
    "text/tab-separated-values": "data",
    "application/json": "data",
    "text/plain": "document",
    "text/markdown": "document",
    "application/pdf": "document",
}
EXTENSIONS: dict[str, str] = {
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".pdf": "application/pdf",
}
SOURCES = frozenset(
    {"files", "chat", "writing", "datalab", "knowledge", "research", "agents", "workspace"}
)
COLUMNS = (
    "id, project_id, name, mime_type, kind, size_bytes, sha256, source, created_at, updated_at"
)


class FileStorageError(Exception):
    """Mensaje apto para el usuario."""


class StoredFileNotFoundError(FileStorageError):
    pass


class FileTooLargeError(FileStorageError):
    pass


class QuotaExceededError(FileStorageError):
    pass


class UnsupportedFileTypeError(FileStorageError):
    pass


class InvalidFileError(FileStorageError):
    pass


def clean_name(name: str) -> str:
    """Solo el nombre (sin carpetas), sin caracteres de control y con un máximo de 200."""
    base = re.split(r"[\\/]", unicodedata.normalize("NFC", name or ""))[-1]
    base = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C").strip(" .")
    if not base:
        raise InvalidFileError("El archivo necesita un nombre")
    return base[:MAX_NAME]


def resolve_type(content_type: str | None, name: str) -> str:
    """El tipo declarado si es uno de los admitidos; si es genérico, el de la extensión."""
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared in TYPES:
        return declared
    match = re.search(r"\.[A-Za-z0-9]+$", name)
    inferred = EXTENSIONS.get(match.group(0).lower()) if match else None
    if inferred is None:
        raise UnsupportedFileTypeError(
            "Tipo de archivo no admitido. Admitidos: CSV, TSV, JSON, TXT, Markdown y PDF."
        )
    return inferred


def check_content(mime_type: str, data: bytes) -> None:
    """El contenido debe corresponder al tipo: un PDF empieza por %PDF-; el resto es texto UTF-8."""
    if mime_type == "application/pdf":
        if not data.startswith(b"%PDF-"):
            raise InvalidFileError("El archivo no es un PDF válido")
        return
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise InvalidFileError("El archivo debe ser texto en UTF-8") from None
    if "\x00" in text:
        raise InvalidFileError("El archivo contiene datos binarios")


def _owned_project(db: sqlite3.Connection, user_id: str, project_id: str | None) -> None:
    if project_id is not None and (
        db.execute(
            "SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ?", (project_id, user_id)
        ).fetchone()
        is None
    ):
        raise StoredFileNotFoundError("Proyecto no encontrado")


def usage(db: sqlite3.Connection, user_id: str) -> dict[str, int]:
    row = db.execute(
        "SELECT COUNT(*) AS files, COALESCE(SUM(size_bytes), 0) AS used FROM files"
        " WHERE owner_user_id = ?",
        (user_id,),
    ).fetchone()
    return {"files": int(row["files"]), "used_bytes": int(row["used"])}


def store_file(
    db: sqlite3.Connection,
    user_id: str,
    *,
    name: str,
    content_type: str | None,
    data: bytes,
    max_bytes: int,
    quota_bytes: int,
    project_id: str | None = None,
    source: str = "files",
) -> dict[str, Any]:
    """Debe llamarse dentro de una transacción de escritura."""
    name = clean_name(name)
    mime_type = resolve_type(content_type, name)
    if not data:
        raise InvalidFileError("El archivo está vacío")
    if len(data) > max_bytes:
        raise FileTooLargeError(f"El archivo supera {max_bytes // (1024 * 1024)} MB")
    check_content(mime_type, data)
    if source not in SOURCES:
        raise InvalidFileError("Origen no válido")
    _owned_project(db, user_id, project_id)
    current = usage(db, user_id)
    if current["files"] >= MAX_FILES_PER_USER:
        raise QuotaExceededError(f"Has llegado al máximo de {MAX_FILES_PER_USER} archivos")
    if current["used_bytes"] + len(data) > quota_bytes:
        raise QuotaExceededError("No queda espacio en tu almacenamiento de archivos")

    sha256 = hashlib.sha256(data).hexdigest()
    db.execute(
        "INSERT INTO file_blobs (sha256, size_bytes, data) VALUES (?, ?, ?)"
        " ON CONFLICT (sha256) DO NOTHING",
        (sha256, len(data), data),
    )
    file_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO files (id, owner_user_id, project_id, name, mime_type, kind, size_bytes,"
        " sha256, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            file_id,
            user_id,
            project_id,
            name,
            mime_type,
            TYPES[mime_type],
            len(data),
            sha256,
            source,
        ),
    )
    return get_file(db, user_id, file_id)


def list_files(
    db: sqlite3.Connection,
    user_id: str,
    *,
    project_id: str | None = None,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    rows = db.execute(
        f"SELECT {COLUMNS} FROM files WHERE owner_user_id = ?"  # noqa: S608  # nosec B608 - columnas fijas
        " AND (? IS NULL OR project_id = ?) AND (? IS NULL OR kind = ?)"
        " ORDER BY updated_at DESC, name",
        (user_id, project_id, project_id, kind, kind),
    ).fetchall()
    return [dict(r) for r in rows]


def get_file(db: sqlite3.Connection, user_id: str, file_id: str) -> dict[str, Any]:
    row = db.execute(
        f"SELECT {COLUMNS} FROM files WHERE id = ? AND owner_user_id = ?",  # noqa: S608  # nosec B608 - columnas fijas
        (file_id, user_id),
    ).fetchone()
    if row is None:
        raise StoredFileNotFoundError("Archivo no encontrado")
    return dict(row)


def read_file(db: sqlite3.Connection, user_id: str, file_id: str) -> tuple[dict[str, Any], bytes]:
    meta = get_file(db, user_id, file_id)
    row = db.execute("SELECT data FROM file_blobs WHERE sha256 = ?", (meta["sha256"],)).fetchone()
    return meta, bytes(row["data"])


def update_file(
    db: sqlite3.Connection, user_id: str, file_id: str, changes: dict[str, Any]
) -> dict[str, Any]:
    """`changes` puede traer `name` y/o `project_id` (None lo saca del proyecto)."""
    current = get_file(db, user_id, file_id)
    name = clean_name(changes["name"]) if "name" in changes else current["name"]
    project_id = changes["project_id"] if "project_id" in changes else current["project_id"]
    _owned_project(db, user_id, project_id)
    db.execute(
        "UPDATE files SET name = ?, project_id = ?, updated_at = CURRENT_TIMESTAMP"
        " WHERE id = ? AND owner_user_id = ?",
        (name, project_id, file_id, user_id),
    )
    return get_file(db, user_id, file_id)


def delete_file(db: sqlite3.Connection, user_id: str, file_id: str) -> None:
    """Borra la entrada y, si nadie más apunta a él, también el contenido."""
    meta = get_file(db, user_id, file_id)
    db.execute("DELETE FROM files WHERE id = ? AND owner_user_id = ?", (file_id, user_id))
    db.execute(
        "DELETE FROM file_blobs WHERE sha256 = ?"
        " AND NOT EXISTS (SELECT 1 FROM files WHERE sha256 = ?)",
        (meta["sha256"], meta["sha256"]),
    )
