"""Workspace Broker y Patch Engine supervisado (ADR-0043).

Los agentes solo proponen PatchSets. Este módulo valida rutas y hashes, registra la aprobación
ligada al hash exacto, crea una copia de recuperación y aplica escrituras atómicas.
"""

from __future__ import annotations

import contextlib
import difflib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any, cast

MAX_WORKSPACES_PER_USER = 100
MAX_OPERATIONS = 50
MAX_FILE_BYTES = 256_000
MAX_TOTAL_BYTES = 1_000_000
MAX_PATCH_JSON_BYTES = 1_500_000
HASH = re.compile(r"^[0-9a-f]{64}$")
TASK_ID = re.compile(r"^[A-Za-z0-9_.:-]{0,64}$")
BLOCKED_COMPONENTS = {
    ".git",
    ".nexaro",
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".docker",
    ".kube",
    ".terraform",
    ".config",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "secrets",
    "credentials",
}
BLOCKED_FILES = {
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    ".npmrc",
    ".netrc",
    ".pypirc",
    ".git-credentials",
    "credentials.json",
    "secrets.json",
    "service-account.json",
    "service_account.json",
    "token.json",
    "id_rsa",
    "id_ed25519",
    ".htpasswd",
    "terraform.tfstate",
    "requirements.txt",
    "requirements-dev.txt",
}


class PatchError(Exception):
    """Error de validación apto para devolver a la API."""


class WorkspaceNotFoundError(PatchError):
    pass


class PatchNotFoundError(PatchError):
    pass


class PatchConflictError(PatchError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_regular_file(path: Path, relative: str) -> tuple[bytes, int]:
    """Lee un archivo regular sin seguir un symlink final y limita memoria antes de leer."""
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        raise PatchConflictError(f"El archivo ha desaparecido: {relative}") from None
    except OSError as error:
        raise PatchError(f"No se pudo abrir el archivo de forma segura: {relative}") from error
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise PatchError(f"La ruta no es un archivo regular: {relative}")
        if metadata.st_size > MAX_FILE_BYTES:
            raise PatchError(f"El archivo supera {MAX_FILE_BYTES} bytes: {relative}")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(65_536, MAX_FILE_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                raise PatchError(f"El archivo supera {MAX_FILE_BYTES} bytes: {relative}")
        return b"".join(chunks), stat.S_IMODE(metadata.st_mode)
    finally:
        os.close(descriptor)


def _open_workspace_directory(
    root: Path, workspace_relative: str, relative_directory: str = ""
) -> int:
    """Abre un directorio de workspace sin seguir symlinks en ningún componente."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root.mkdir(parents=True, exist_ok=True)
    try:
        current_fd = os.open(root, flags)
    except OSError as error:
        raise PatchError("No se pudo abrir de forma segura la raíz de workspaces") from error
    try:
        parts = tuple(workspace_relative.split("/")) + (
            tuple(relative_directory.split("/")) if relative_directory else ()
        )
        for part in parts:
            try:
                next_fd = os.open(part, flags, dir_fd=current_fd)
            except OSError as error:
                raise PatchError("El directorio solicitado no existe o no es seguro") from error
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except Exception:
        os.close(current_fd)
        raise


def _open_workspace_parent(
    root: Path, workspace_relative: str, relative: str, *, create: bool = False
) -> tuple[int, str]:
    """Abre el padre del archivo recorriendo cada directorio con openat/O_NOFOLLOW.

    Devuelve un descriptor del directorio final y el nombre del archivo. El llamador
    debe cerrar el descriptor. Las operaciones posteriores usan dir_fd, no rutas resueltas.
    """
    directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root.mkdir(parents=True, exist_ok=True)
    try:
        current_fd = os.open(root, directory_flags)
    except OSError as error:
        raise PatchError("No se pudo abrir de forma segura la raíz de workspaces") from error
    try:
        # El workspace debe existir previamente y nunca se crea como efecto lateral
        # de una escritura de archivo. Solo los directorios internos del archivo
        # pueden crearse cuando create=True.
        for part in workspace_relative.split("/"):
            try:
                next_fd = os.open(part, directory_flags, dir_fd=current_fd)
            except OSError as error:
                raise WorkspaceNotFoundError(workspace_relative) from error
            os.close(current_fd)
            current_fd = next_fd
        for part in relative.split("/")[:-1]:
            try:
                next_fd = os.open(part, directory_flags, dir_fd=current_fd)
            except FileNotFoundError:
                if not create:
                    raise PatchConflictError(f"No existe el directorio padre: {relative}") from None
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, mode=0o755, dir_fd=current_fd)
                next_fd = os.open(part, directory_flags, dir_fd=current_fd)
            except OSError as error:
                raise PatchError(f"Directorio padre no seguro: {relative}") from error
            os.close(current_fd)
            current_fd = next_fd
        return current_fd, relative.split("/")[-1]
    except Exception:
        os.close(current_fd)
        raise


def _read_workspace_file_at(
    root: Path, workspace_relative: str, relative: str
) -> tuple[bytes, int]:
    parent_fd, name = _open_workspace_parent(root, workspace_relative, relative)
    try:
        try:
            descriptor = os.open(name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=parent_fd)
        except FileNotFoundError:
            raise PatchConflictError(f"El archivo ha desaparecido: {relative}") from None
        except OSError as error:
            raise PatchError(f"No se pudo abrir el archivo de forma segura: {relative}") from error
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_FILE_BYTES:
                raise PatchError(f"Archivo no regular o demasiado grande: {relative}")
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = os.read(descriptor, min(65_536, MAX_FILE_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_FILE_BYTES:
                    raise PatchError(f"El archivo supera {MAX_FILE_BYTES} bytes: {relative}")
            return b"".join(chunks), stat.S_IMODE(metadata.st_mode)
        finally:
            os.close(descriptor)
    finally:
        os.close(parent_fd)


def _workspace_file_exists_at(root: Path, workspace_relative: str, relative: str) -> bool:
    try:
        parent_fd, name = _open_workspace_parent(root, workspace_relative, relative)
    except PatchConflictError:
        # Un padre inexistente equivale a un destino aún no creado. Los symlinks y
        # otros errores de apertura siguen siendo rechazados por _open_workspace_parent.
        return False
    try:
        try:
            metadata = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(metadata.st_mode):
            raise PatchError(f"La ruta no es un archivo regular: {relative}")
        return True
    finally:
        os.close(parent_fd)


def _write_workspace_file_at(
    root: Path,
    workspace_relative: str,
    relative: str,
    data: bytes,
    mode: int,
    *,
    exclusive: bool = False,
) -> None:
    parent_fd, name = _open_workspace_parent(root, workspace_relative, relative, create=True)
    temporary = f".nexaro-patch-{uuid.uuid4().hex}.tmp"
    descriptor = -1
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
            dir_fd=parent_fd,
        )
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fchmod(descriptor, mode)
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        if exclusive:
            try:
                os.link(
                    temporary,
                    name,
                    src_dir_fd=parent_fd,
                    dst_dir_fd=parent_fd,
                    follow_symlinks=False,
                )
            except FileExistsError:
                raise PatchConflictError(
                    f"El archivo apareció durante la aplicación: {relative}"
                ) from None
            os.unlink(temporary, dir_fd=parent_fd)
        else:
            os.replace(temporary, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        os.fsync(parent_fd)
    except Exception:
        if descriptor >= 0:
            os.close(descriptor)
        with contextlib.suppress(OSError):
            os.unlink(temporary, dir_fd=parent_fd)
        raise
    finally:
        os.close(parent_fd)


def _unlink_workspace_file_at(root: Path, workspace_relative: str, relative: str) -> None:
    parent_fd, name = _open_workspace_parent(root, workspace_relative, relative)
    try:
        try:
            metadata = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if not stat.S_ISREG(metadata.st_mode):
            raise PatchError(f"La ruta no es un archivo regular: {relative}")
        os.unlink(name, dir_fd=parent_fd)
        os.fsync(parent_fd)
    finally:
        os.close(parent_fd)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _workspace_paths_overlap(first: str, second: str) -> bool:
    left = unicodedata.normalize("NFC", first).casefold().rstrip("/")
    right = unicodedata.normalize("NFC", second).casefold().rstrip("/")
    return left == right or left.startswith(right + "/") or right.startswith(left + "/")


def _safe_relative_path(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 240:
        raise PatchError("Ruta no válida")
    if (
        value != unicodedata.normalize("NFC", value)
        or value.startswith(("/", "\\"))
        or "\\" in value
        or "\x00" in value
        or ":" in value
    ):
        raise PatchError("La ruta debe ser relativa, NFC y usar separadores POSIX")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise PatchError("La ruta contiene caracteres de control")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise PatchError("La ruta contiene componentes no permitidos")
    if any(part.endswith((".", " ")) for part in parts):
        raise PatchError("La ruta contiene un nombre ambiguo para Windows")
    reserved = {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
    for index, part in enumerate(parts):
        lower = part.casefold()
        stem = part.split(".", 1)[0].rstrip(" .").casefold()
        if stem in reserved:
            raise PatchError("La ruta contiene un nombre reservado")
        if (
            lower == ".github"
            and index + 1 < len(parts)
            and parts[index + 1].casefold() in {"workflows", "actions"}
        ):
            raise PatchError("Los workflows y acciones CI están protegidos")
        if lower in BLOCKED_COMPONENTS or lower.startswith(".env"):
            raise PatchError("La ruta apunta a un archivo o directorio protegido")
        if lower in BLOCKED_FILES or lower.startswith(
            ("dockerfile.", "compose.", "docker-compose.", "requirements-")
        ):
            raise PatchError("La ruta apunta a configuración protegida o credenciales")
        if lower.startswith(("id_rsa.", "id_ed25519.")):
            raise PatchError("La ruta apunta a una clave SSH")
        if lower.endswith(
            (
                ".pem",
                ".key",
                ".p12",
                ".pfx",
                ".db",
                ".sqlite",
                ".sqlite3",
                ".tfstate",
                ".tfstate.backup",
                ".kdbx",
                ".jks",
                ".keystore",
            )
        ):
            raise PatchError("No se permiten secretos, claves ni bases de datos")
    return str(PurePosixPath(*parts))


def _workspace_path(root: Path, relative: str) -> Path:
    if root.is_symlink():
        raise PatchError("El directorio raíz de workspaces no puede ser un enlace simbólico")
    root.mkdir(parents=True, exist_ok=True)
    resolved_root = root.resolve(strict=True)
    current = resolved_root
    for part in relative.split("/"):
        current = current / part
        if current.is_symlink():
            raise PatchError("El workspace contiene un enlace simbólico")
    resolved = current.resolve(strict=False)
    try:
        resolved.relative_to(resolved_root)
    except ValueError:
        raise PatchError("La ruta sale del directorio de workspaces") from None
    return resolved


def create_workspace(
    db: sqlite3.Connection,
    user_id: str,
    root: Path,
    name: str,
    project_id: str | None = None,
    relative_path: str | None = None,
) -> dict[str, Any]:
    clean_name = " ".join(name.split())
    if not clean_name or len(clean_name) > 120:
        raise PatchError("El nombre del workspace debe tener entre 1 y 120 caracteres")
    (count,) = db.execute(
        "SELECT COUNT(*) FROM factory_workspaces WHERE owner_user_id = ?", (user_id,)
    ).fetchone()
    if count >= MAX_WORKSPACES_PER_USER:
        raise PatchError(f"Máximo {MAX_WORKSPACES_PER_USER} workspaces por usuario")
    workspace_id = str(uuid.uuid4())
    created_directory = False
    if relative_path:
        relative = _safe_relative_path(relative_path)
        if not relative.isascii():
            raise PatchError("La ruta del workspace debe usar caracteres ASCII")
        path = _workspace_path(root, relative)
        if not path.exists() or not path.is_dir():
            raise PatchError("El directorio seleccionado no existe dentro de NEXARO_WORKSPACE_ROOT")
    else:
        relative = workspace_id
        path = _workspace_path(root, relative)
        path.mkdir(parents=False, exist_ok=False)
        created_directory = True
    registered_paths = db.execute("SELECT relative_path FROM factory_workspaces").fetchall()
    if any(_workspace_paths_overlap(relative, row["relative_path"]) for row in registered_paths):
        if created_directory:
            path.rmdir()
        raise PatchError("El directorio se solapa con otro workspace registrado")
    try:
        db.execute(
            """INSERT INTO factory_workspaces
               (id, owner_user_id, project_id, relative_path, relative_path_key, name)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                workspace_id,
                user_id,
                project_id,
                relative,
                unicodedata.normalize("NFC", relative).casefold(),
                clean_name,
            ),
        )
    except Exception:
        if created_directory:
            path.rmdir()
        raise
    return get_workspace(db, user_id, workspace_id)


def get_workspace(db: sqlite3.Connection, user_id: str, workspace_id: str) -> dict[str, Any]:
    row = db.execute(
        """SELECT id, project_id, relative_path, name, created_at, updated_at
           FROM factory_workspaces WHERE id = ? AND owner_user_id = ?""",
        (workspace_id, user_id),
    ).fetchone()
    if row is None:
        raise WorkspaceNotFoundError(workspace_id)
    return dict(row)


def list_workspaces(db: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        """SELECT id, project_id, relative_path, name, created_at, updated_at
           FROM factory_workspaces WHERE owner_user_id = ?
           ORDER BY updated_at DESC, name""",
        (user_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def list_workspace_files(
    db: sqlite3.Connection,
    user_id: str,
    workspace_id: str,
    root: Path,
    relative_directory: str = "",
) -> list[dict[str, Any]]:
    record = get_workspace(db, user_id, workspace_id)
    directory_relative = _safe_relative_path(relative_directory) if relative_directory else ""
    directory_fd = _open_workspace_directory(root, record["relative_path"], directory_relative)
    items: list[dict[str, Any]] = []
    try:
        names = sorted(os.listdir(directory_fd), key=str.casefold)
        for name in names:
            if name.casefold() in BLOCKED_COMPONENTS or name.casefold().startswith(".env"):
                continue
            relative = f"{directory_relative}/{name}" if directory_relative else name
            try:
                _safe_relative_path(relative)
                metadata = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except (PatchError, OSError):
                continue
            if stat.S_ISDIR(metadata.st_mode):
                items.append({"path": relative, "kind": "directory"})
            elif stat.S_ISREG(metadata.st_mode):
                items.append({"path": relative, "kind": "file", "size_bytes": metadata.st_size})
            if len(items) >= 500:
                break
    finally:
        os.close(directory_fd)
    return items


def read_workspace_file(
    db: sqlite3.Connection,
    user_id: str,
    workspace_id: str,
    root: Path,
    relative_path: str,
) -> dict[str, Any]:
    record = get_workspace(db, user_id, workspace_id)
    relative = _safe_relative_path(relative_path)
    data, _ = _read_workspace_file_at(root, record["relative_path"], relative)
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        raise PatchError("Solo se admiten archivos UTF-8") from None
    return {"path": relative, "content": content, "sha256": _sha(data), "size_bytes": len(data)}


def _prepare_operations(
    root: Path, workspace_relative: str, operations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not 1 <= len(operations) <= MAX_OPERATIONS:
        raise PatchError(f"Un PatchSet debe contener entre 1 y {MAX_OPERATIONS} operaciones")
    prepared: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_bytes = 0
    for item in operations:
        if not isinstance(item, dict):
            raise PatchError("Operación de PatchSet no válida")
        allowed_fields = {"operation", "path", "content", "content_sha256", "base_sha256", "reason"}
        if set(item) - allowed_fields:
            raise PatchError("La operación contiene campos no permitidos")
        operation = item.get("operation")
        if operation not in {"add", "modify", "delete"}:
            raise PatchError("Operación permitida: add, modify o delete")
        relative = _safe_relative_path(item.get("path"))
        folded = relative.casefold()
        if folded in seen:
            raise PatchError("El PatchSet contiene rutas repetidas")
        seen.add(folded)
        reason = str(item.get("reason") or "").strip()
        if not reason or len(reason) > 500:
            raise PatchError("Cada archivo necesita una justificación de hasta 500 caracteres")
        base_hash = item.get("base_sha256")
        content = item.get("content")
        content_hash = item.get("content_sha256")
        exists = _workspace_file_exists_at(root, workspace_relative, relative)
        if operation == "add":
            if exists or base_hash is not None:
                raise PatchConflictError(f"El archivo que se quiere crear ya existe: {relative}")
        else:
            if not exists:
                raise PatchConflictError(f"No existe un archivo regular para {relative}")
            if not isinstance(base_hash, str) or not HASH.fullmatch(base_hash):
                raise PatchError("modify y delete requieren base_sha256")
            current, _ = _read_workspace_file_at(root, workspace_relative, relative)
            if _sha(current) != base_hash:
                raise PatchConflictError(
                    f"El archivo cambió desde que se preparó el PatchSet: {relative}"
                )
            try:
                current.decode("utf-8")
            except UnicodeDecodeError:
                raise PatchError(f"Solo se admiten archivos de texto UTF-8: {relative}") from None
        if operation == "delete":
            if content is not None or content_hash is not None:
                raise PatchError("Una operación delete no puede incluir contenido")
            clean_content = None
            clean_hash = None
        else:
            if not isinstance(content, str) or "\x00" in content:
                raise PatchError("El contenido debe ser texto UTF-8")
            encoded = content.encode("utf-8")
            if len(encoded) > MAX_FILE_BYTES:
                raise PatchError(f"El contenido supera {MAX_FILE_BYTES} bytes: {relative}")
            total_bytes += len(encoded)
            clean_hash = _sha(encoded)
            if content_hash != clean_hash:
                raise PatchError(f"content_sha256 no coincide: {relative}")
            clean_content = content
        prepared.append(
            {
                "operation": operation,
                "path": relative,
                "content": clean_content,
                "content_sha256": clean_hash,
                "base_sha256": base_hash,
                "reason": reason,
            }
        )
    if total_bytes > MAX_TOTAL_BYTES:
        raise PatchError(f"El PatchSet supera el límite total de {MAX_TOTAL_BYTES} bytes")
    return prepared


def create_patch_set(
    db: sqlite3.Connection,
    user_id: str,
    workspace_id: str,
    root: Path,
    *,
    summary: str,
    operations: list[dict[str, Any]],
    task_id: str = "",
) -> dict[str, Any]:
    workspace_record = get_workspace(db, user_id, workspace_id)
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 500:
        raise PatchError("El resumen debe tener entre 1 y 500 caracteres")
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise PatchError("task_id no válido")
    workspace = _workspace_path(root, workspace_record["relative_path"])
    if not workspace.is_dir():
        raise WorkspaceNotFoundError(workspace_id)
    prepared = _prepare_operations(root, workspace_record["relative_path"], operations)
    payload = {
        "schema_version": 1,
        "workspace_id": workspace_id,
        "owner_user_id": user_id,
        "task_id": task_id,
        "summary": summary.strip(),
        "operations": prepared,
    }
    serialized = _canonical(payload)
    if len(serialized.encode("utf-8")) > MAX_PATCH_JSON_BYTES:
        raise PatchError("El PatchSet supera el tamaño máximo")
    patch_hash = _sha(serialized.encode("utf-8"))
    patch_id = str(uuid.uuid4())
    expires = (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat()
    db.execute(
        """INSERT INTO factory_patch_sets
           (id, workspace_id, owner_user_id, task_id, summary, patch_json, patch_hash, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            patch_id,
            workspace_id,
            user_id,
            task_id,
            summary.strip(),
            serialized,
            patch_hash,
            expires,
        ),
    )
    return get_patch_set(db, user_id, workspace_id, patch_id)


def _patch_row(
    db: sqlite3.Connection, user_id: str, workspace_id: str, patch_id: str
) -> sqlite3.Row:
    row = db.execute(
        """SELECT * FROM factory_patch_sets
           WHERE id = ? AND workspace_id = ? AND owner_user_id = ?""",
        (patch_id, workspace_id, user_id),
    ).fetchone()
    if row is None:
        raise PatchNotFoundError(patch_id)
    return cast(sqlite3.Row, row)


def get_patch_set(
    db: sqlite3.Connection, user_id: str, workspace_id: str, patch_id: str
) -> dict[str, Any]:
    row = _patch_row(db, user_id, workspace_id, patch_id)
    result = dict(row)
    result["patch"] = json.loads(result.pop("patch_json"))
    return result


def patch_diff(
    db: sqlite3.Connection, user_id: str, workspace_id: str, patch_id: str, root: Path
) -> str:
    patch = get_patch_set(db, user_id, workspace_id, patch_id)
    workspace_record = get_workspace(db, user_id, workspace_id)
    chunks: list[str] = []
    for operation in patch["patch"]["operations"]:
        relative = operation["path"]
        old: list[str] = []
        if _workspace_file_exists_at(root, workspace_record["relative_path"], relative):
            data, _ = _read_workspace_file_at(root, workspace_record["relative_path"], relative)
            try:
                old = data.decode("utf-8").splitlines(keepends=True)
            except UnicodeDecodeError:
                raise PatchError(f"Solo se admiten archivos UTF-8: {relative}") from None
        new = (operation["content"] or "").splitlines(keepends=True)
        if operation["operation"] == "delete":
            new = []
        chunks.extend(
            difflib.unified_diff(
                old, new, fromfile=f"a/{relative}", tofile=f"b/{relative}", lineterm=""
            )
        )
    return "\n".join(chunks)[:300_000]


def approve_patch_set(
    db: sqlite3.Connection,
    user_id: str,
    workspace_id: str,
    patch_id: str,
    patch_hash: str,
) -> dict[str, Any]:
    row = _patch_row(db, user_id, workspace_id, patch_id)
    payload = json.loads(row["patch_json"])
    if payload.get("schema_version") != 1:
        raise PatchError("Versión de PatchSet no compatible")
    if _sha(_canonical(payload).encode("utf-8")) != row["patch_hash"]:
        raise PatchError("El contenido del PatchSet ya no coincide con su hash")
    if row["status"] != "pending_approval":
        raise PatchError("El PatchSet ya no está pendiente de aprobación")
    if row["expires_at"] < _now():
        db.execute("UPDATE factory_patch_sets SET status = 'expired' WHERE id = ?", (patch_id,))
        db.commit()
        raise PatchError("La propuesta ha caducado; genera un PatchSet nuevo")
    if not HASH.fullmatch(patch_hash) or patch_hash != row["patch_hash"]:
        raise PatchError("El hash aprobado no coincide con la propuesta")
    db.execute(
        """UPDATE factory_patch_sets
           SET status = 'approved', approved_hash = ?, approved_at = CURRENT_TIMESTAMP
           WHERE id = ? AND owner_user_id = ? AND status = 'pending_approval'""",
        (patch_hash, patch_id, user_id),
    )
    return get_patch_set(db, user_id, workspace_id, patch_id)


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        # Windows y algunos sistemas de archivos no permiten fsync sobre directorios.
        return


def _write_backup_file(path: Path, data: bytes, mode: int) -> None:
    """Crea un backup sin seguir enlaces y conserva el modo original del archivo."""
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    try:
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fchmod(descriptor, mode)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _restore_backup(root: Path, workspace_relative: str, backup_dir: Path) -> None:
    if backup_dir.is_symlink() or backup_dir.parent.is_symlink() or not backup_dir.is_dir():
        raise PatchError("El directorio de recuperación no es seguro")
    files_root = backup_dir / "files"
    if files_root.is_symlink() or not files_root.is_dir():
        raise PatchError("El contenido de la copia de recuperación no es seguro")
    manifest_path = backup_dir / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise PatchError("No existe el manifiesto de recuperación del PatchSet")
    manifest_data, _ = _read_regular_file(manifest_path, "manifest.json")
    manifest = json.loads(manifest_data.decode("utf-8"))
    for entry in reversed(manifest):
        relative = _safe_relative_path(entry["path"])
        if entry["existed"]:
            source = backup_dir / "files" / Path(*relative.split("/"))
            if source.is_symlink() or not source.is_file():
                raise PatchError(f"Falta una copia de recuperación segura: {relative}")
            data, mode = _read_regular_file(source, relative)
            _write_workspace_file_at(root, workspace_relative, relative, data, mode)
        elif _workspace_file_exists_at(root, workspace_relative, relative):
            expected_hash = entry.get("created_sha256")
            if expected_hash:
                current, _ = _read_workspace_file_at(root, workspace_relative, relative)
                if _sha(current) == expected_hash:
                    _unlink_workspace_file_at(root, workspace_relative, relative)


def apply_patch_set(
    db: sqlite3.Connection,
    user_id: str,
    workspace_id: str,
    patch_id: str,
    root: Path,
    backup_root: Path,
    approved_hash: str,
) -> dict[str, Any]:
    row = _patch_row(db, user_id, workspace_id, patch_id)
    if row["status"] != "approved" or row["approved_hash"] != row["patch_hash"]:
        raise PatchError("El PatchSet no tiene una aprobación válida")
    if approved_hash != row["patch_hash"]:
        raise PatchError("El hash solicitado no coincide con el aprobado")
    if row["expires_at"] < _now():
        db.execute("UPDATE factory_patch_sets SET status = 'expired' WHERE id = ?", (patch_id,))
        db.commit()
        raise PatchError("La aprobación ha caducado")
    workspace_record = get_workspace(db, user_id, workspace_id)
    payload = json.loads(row["patch_json"])
    if payload.get("schema_version") != 1:
        raise PatchError("Versión de PatchSet no compatible")
    if _sha(_canonical(payload).encode("utf-8")) != row["patch_hash"]:
        raise PatchError("El contenido del PatchSet ya no coincide con su hash")
    try:
        operations = _prepare_operations(
            root, workspace_record["relative_path"], payload["operations"]
        )
    except PatchConflictError:
        db.execute(
            "UPDATE factory_patch_sets SET status = 'conflict' WHERE id = ?",
            (patch_id,),
        )
        db.commit()
        raise
    if backup_root.is_symlink():
        raise PatchError("El directorio de copias no puede ser un enlace simbólico")
    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if backup_root.is_symlink() or not backup_root.is_dir():
        raise PatchError("El directorio de copias no es seguro")
    os.chmod(backup_root, 0o700)
    backup_dir = backup_root / patch_id
    if backup_dir.is_symlink():
        raise PatchError("La copia de recuperación no puede ser un enlace simbólico")
    try:
        # No borrar una copia existente: otra petición podría estar preparándola
        # para el mismo PatchSet. Ante restos de una interrupción, fallar de forma segura.
        backup_dir.mkdir(mode=0o700, exist_ok=False)
        os.chmod(backup_dir, 0o700)
    except FileExistsError:
        raise PatchConflictError(
            "Ya existe una copia de recuperación para este PatchSet; requiere revisión"
        ) from None
    cleanup_backup = True
    manifest: list[dict[str, Any]] = []
    try:
        for operation in operations:
            relative = operation["path"]
            existed = _workspace_file_exists_at(root, workspace_record["relative_path"], relative)
            manifest.append(
                {
                    "path": relative,
                    "existed": existed,
                    "created_sha256": (
                        operation["content_sha256"] if operation["operation"] == "add" else None
                    ),
                }
            )
            if existed:
                backup = backup_dir / "files" / Path(*relative.split("/"))
                backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                parent = backup.parent
                while parent != backup_dir:
                    os.chmod(parent, 0o700)
                    parent = parent.parent
                data, mode = _read_workspace_file_at(
                    root, workspace_record["relative_path"], relative
                )
                _write_backup_file(backup, data, mode)
                _fsync_directory(backup.parent)
        manifest_path = backup_dir / "manifest.json"
        _write_backup_file(manifest_path, _canonical(manifest).encode("utf-8"), 0o600)
        _fsync_directory(backup_dir)
        try:
            transition = db.execute(
                "UPDATE factory_patch_sets SET status = 'applying' "
                "WHERE id = ? AND status = 'approved'",
                (patch_id,),
            )
        except sqlite3.IntegrityError as error:
            raise PatchConflictError(
                "Ya existe una aplicación activa para este workspace"
            ) from error
        if transition.rowcount != 1:
            raise PatchConflictError("El PatchSet ya está siendo aplicado o cambió de estado")
        db.commit()
        cleanup_backup = False
        try:
            for operation in operations:
                relative = operation["path"]
                existed = _workspace_file_exists_at(
                    root, workspace_record["relative_path"], relative
                )
                if operation["operation"] == "add":
                    if existed:
                        raise PatchConflictError(
                            f"El archivo apareció después de la aprobación: {relative}"
                        )
                    mode = 0o644
                else:
                    if not existed:
                        raise PatchConflictError(f"El archivo base ya no existe: {relative}")
                    current, mode = _read_workspace_file_at(
                        root, workspace_record["relative_path"], relative
                    )
                    if _sha(current) != operation["base_sha256"]:
                        raise PatchConflictError(
                            f"El archivo cambió después de la aprobación: {relative}"
                        )
                if operation["operation"] == "delete":
                    _unlink_workspace_file_at(root, workspace_record["relative_path"], relative)
                    continue
                encoded = operation["content"].encode("utf-8")
                _write_workspace_file_at(
                    root,
                    workspace_record["relative_path"],
                    relative,
                    encoded,
                    mode,
                    exclusive=operation["operation"] == "add",
                )
                written, _ = _read_workspace_file_at(
                    root, workspace_record["relative_path"], relative
                )
                if _sha(written) != operation["content_sha256"]:
                    raise PatchError(
                        f"No se pudo verificar el archivo aplicado: {operation['path']}"
                    )
            db.execute(
                """UPDATE factory_patch_sets SET status = 'applied', applied_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND status = 'applying'""",
                (patch_id,),
            )
            db.commit()
            cleanup_backup = True
        except Exception as error:
            try:
                _restore_backup(root, workspace_record["relative_path"], backup_dir)
            except Exception as restore_error:
                raise PatchError(
                    "Falló la aplicación y también la recuperación "
                    f"({type(restore_error).__name__})"
                ) from error
            db.execute(
                """UPDATE factory_patch_sets SET status = 'failed', failure_reason = ?
                   WHERE id = ?""",
                (type(error).__name__, patch_id),
            )
            db.commit()
            cleanup_backup = True
            raise PatchError(f"No se pudo aplicar el PatchSet ({type(error).__name__})") from error
    finally:
        if cleanup_backup and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
    return get_patch_set(db, user_id, workspace_id, patch_id)


def recover_incomplete_patches(db: sqlite3.Connection, root: Path, backup_root: Path) -> int:
    if backup_root.is_symlink():
        raise PatchError("El directorio de copias no puede ser un enlace simbólico")
    rows = db.execute(
        """SELECT p.id, p.workspace_id, w.relative_path
           FROM factory_patch_sets p JOIN factory_workspaces w ON w.id = p.workspace_id
           WHERE p.status = 'applying'"""
    ).fetchall()
    recovered = 0
    for row in rows:
        backup_dir = backup_root / row["id"]
        _restore_backup(root, row["relative_path"], backup_dir)
        db.execute(
            """UPDATE factory_patch_sets SET status = 'failed',
               failure_reason = 'recovered_after_restart' WHERE id = ?""",
            (row["id"],),
        )
        db.commit()
        shutil.rmtree(backup_dir, ignore_errors=True)
        recovered += 1
    return recovered
