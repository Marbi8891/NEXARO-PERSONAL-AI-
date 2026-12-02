"""PatchSets tipados para la Fábrica (ADR-0042).

Este módulo valida propuestas y registra aprobaciones vinculadas al SHA-256 exacto.
No escribe en el filesystem ni ejecuta comandos: el repositorio todavía no dispone de un
resolver de workspaces seguro que vincule un proyecto con un directorio autorizado.
"""

import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from pathlib import PurePosixPath
from typing import Any

MAX_OPERATIONS = 25
MAX_FILE_CHARS = 100_000
MAX_TOTAL_CHARS = 1_000_000
MAX_TASK_ID = 100
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_WINDOWS_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_PROTECTED_NAMES = {
    ".git",
    ".env",
    ".env.local",
    ".env.production",
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".docker",
    ".kube",
    ".terraform",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    "secrets",
    "credentials",
    "id_rsa",
    "id_ed25519",
}
_PROTECTED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".kdbx"}


class PatchSetValidationError(ValueError):
    """La propuesta no cumple el contrato de cambios."""


class PatchSetNotFoundError(Exception):
    """El PatchSet no existe o no pertenece al usuario/proyecto."""


class PatchSetConflictError(Exception):
    """El estado o el hash ya no permiten la operación."""


def _validate_path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 240:
        raise PatchSetValidationError("Ruta vacía o demasiado larga")
    if value != unicodedata.normalize("NFC", value):
        raise PatchSetValidationError("La ruta debe estar normalizada en Unicode NFC")
    if value.startswith("/") or value.startswith("\\\\") or "\\" in value or ":" in value:
        raise PatchSetValidationError("La ruta debe ser relativa y usar separadores POSIX")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise PatchSetValidationError("La ruta contiene caracteres de control")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise PatchSetValidationError("La ruta contiene segmentos no permitidos")
    if any(part.endswith((".", " ")) for part in parts):
        raise PatchSetValidationError("La ruta contiene un nombre ambiguo para Windows")
    for part in parts:
        stem = part.split(".", 1)[0].rstrip(" .").casefold()
        if stem in _WINDOWS_RESERVED:
            raise PatchSetValidationError("La ruta contiene un nombre reservado")
        if (
            part.casefold() in _PROTECTED_NAMES
            or part.casefold().startswith(".env.")
            or part.casefold().endswith(tuple(_PROTECTED_SUFFIXES))
        ):
            raise PatchSetValidationError("La ruta apunta a un archivo o directorio protegido")
    return str(PurePosixPath(*parts))


def validate_patchset(
    task_id: Any,
    operations: Any,
    *,
    owner_user_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Valida estructura y calcula un hash canónico; no accede al workspace."""
    if not isinstance(task_id, str) or not task_id.strip() or len(task_id) > MAX_TASK_ID:
        raise PatchSetValidationError("Identificador de tarea no válido")
    if not isinstance(operations, list) or not 1 <= len(operations) <= MAX_OPERATIONS:
        raise PatchSetValidationError(
            f"La propuesta debe incluir entre 1 y {MAX_OPERATIONS} operaciones"
        )

    clean: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = 0
    for raw in operations:
        if not isinstance(raw, dict):
            raise PatchSetValidationError("Cada operación debe ser un objeto")
        operation = raw.get("operation")
        if not isinstance(operation, str) or operation not in {"add", "modify", "delete"}:
            raise PatchSetValidationError("Operación no permitida")
        path = _validate_path(raw.get("path"))
        folded = path.casefold()
        if folded in seen:
            raise PatchSetValidationError("La propuesta contiene rutas duplicadas")
        seen.add(folded)

        expected = raw.get("expected_sha256")
        if operation == "add":
            if expected is not None:
                raise PatchSetValidationError("Una operación add no admite hash base")
        elif not isinstance(expected, str) or not _SHA256.fullmatch(expected):
            raise PatchSetValidationError("modify/delete requieren el SHA-256 del archivo base")

        text = raw.get("content")
        if operation == "delete":
            if text is not None:
                raise PatchSetValidationError("delete no admite contenido")
        else:
            if not isinstance(text, str) or "\x00" in text:
                raise PatchSetValidationError("El contenido debe ser texto UTF-8 sin bytes NUL")
            if len(text) > MAX_FILE_CHARS:
                raise PatchSetValidationError("El contenido de un archivo supera el límite")
            try:
                encoded = text.encode("utf-8", errors="strict")
            except UnicodeEncodeError:
                raise PatchSetValidationError("El contenido no es UTF-8 válido") from None
            total += len(encoded)
            if total > MAX_TOTAL_CHARS:
                raise PatchSetValidationError("La propuesta supera el tamaño total permitido")

        clean.append(
            {
                "operation": operation,
                "path": path,
                "expected_sha256": expected,
                "content": text,
            }
        )

    canonical = {
        "version": 1,
        "owner_user_id": owner_user_id,
        "project_id": project_id,
        "task_id": task_id.strip(),
        "operations": sorted(clean, key=lambda item: item["path"].casefold()),
    }
    encoded = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return {"version": 1, "task_id": canonical["task_id"], "operations": clean, "sha256": digest}


def create_patchset(
    db: sqlite3.Connection,
    owner_user_id: str,
    project_id: str,
    task_id: str,
    operations: list[dict[str, Any]],
) -> dict[str, Any]:
    patchset = validate_patchset(
        task_id, operations, owner_user_id=owner_user_id, project_id=project_id
    )
    patchset_id = str(uuid.uuid4())
    payload = json.dumps(
        {
            "version": patchset["version"],
            "task_id": patchset["task_id"],
            "operations": patchset["operations"],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if len(payload.encode("utf-8")) > 1_200_000:
        raise PatchSetValidationError("La propuesta serializada supera el límite permitido")
    db.execute(
        "INSERT INTO factory_patchsets "
        "(id, owner_user_id, project_id, task_id, patchset_sha256, payload_json) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (patchset_id, owner_user_id, project_id, patchset["task_id"], patchset["sha256"], payload),
    )
    return {
        "id": patchset_id,
        "project_id": project_id,
        "task_id": patchset["task_id"],
        "sha256": patchset["sha256"],
        "status": "pending",
        "operations": [
            {
                "operation": item["operation"],
                "path": item["path"],
                "expected_sha256": item["expected_sha256"],
                "content": item["content"],
            }
            for item in patchset["operations"]
        ],
        "application_enabled": False,
        "execution_enabled": False,
    }


def list_patchsets(
    db: sqlite3.Connection, owner_user_id: str, project_id: str
) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT id, task_id, patchset_sha256, status, approved_at, created_at "
        "FROM factory_patchsets WHERE owner_user_id = ? AND project_id = ? "
        "ORDER BY created_at DESC, id",
        (owner_user_id, project_id),
    ).fetchall()
    return [dict(row) for row in rows]


def get_patchset(
    db: sqlite3.Connection, owner_user_id: str, project_id: str, patchset_id: str
) -> dict[str, Any]:
    row = db.execute(
        "SELECT id, task_id, patchset_sha256, payload_json, status, approved_at "
        "FROM factory_patchsets WHERE id = ? AND owner_user_id = ? AND project_id = ?",
        (patchset_id, owner_user_id, project_id),
    ).fetchone()
    if row is None:
        raise PatchSetNotFoundError
    payload = json.loads(row["payload_json"])
    return {
        "id": row["id"],
        "project_id": project_id,
        "task_id": row["task_id"],
        "sha256": row["patchset_sha256"],
        "status": row["status"],
        "approved_at": row["approved_at"],
        "operations": payload["operations"],
        "application_enabled": False,
        "execution_enabled": False,
    }


def approve_patchset(
    db: sqlite3.Connection,
    owner_user_id: str,
    project_id: str,
    patchset_id: str,
    approved_sha256: str,
) -> dict[str, Any]:
    if not _SHA256.fullmatch(approved_sha256):
        raise PatchSetValidationError("Hash de aprobación no válido")
    row = db.execute(
        "SELECT patchset_sha256, status FROM factory_patchsets "
        "WHERE id = ? AND owner_user_id = ? AND project_id = ?",
        (patchset_id, owner_user_id, project_id),
    ).fetchone()
    if row is None:
        raise PatchSetNotFoundError
    if row["status"] != "pending" or row["patchset_sha256"] != approved_sha256:
        raise PatchSetConflictError
    cursor = db.execute(
        "UPDATE factory_patchsets SET status = 'approved', approved_sha256 = ?, "
        "approved_by = ?, approved_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP "
        "WHERE id = ? AND owner_user_id = ? AND project_id = ? AND status = 'pending' "
        "AND patchset_sha256 = ?",
        (approved_sha256, owner_user_id, patchset_id, owner_user_id, project_id, approved_sha256),
    )
    if cursor.rowcount != 1:
        raise PatchSetConflictError
    return {
        "id": patchset_id,
        "sha256": approved_sha256,
        "status": "approved",
        "approved_only": True,
        "application_enabled": False,
        "execution_enabled": False,
    }
