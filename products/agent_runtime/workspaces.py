"""Workspaces confinados por usuario y proyecto (APEX M1).

Modelo de amenaza: un usuario autenticado intenta leer o escribir fuera de su workspace,
en el de otro usuario o en otro proyecto suyo, mediante identificadores manipulados, rutas
relativas (`..`, absolutas, separadores raros) o enlaces simbólicos plantados dentro del
propio workspace.

Defensas:
- Los identificadores externos nunca forman parte de una ruta: el directorio de cada pareja
  propietario/proyecto es `sha256(propietario \\0 proyecto)`. La API comprueba ANTES, en la base
  de datos, que el proyecto pertenece al usuario autenticado.
- Toda operación recorre la ruta componente a componente desde un descriptor del workspace con
  `O_NOFOLLOW`: un enlace simbólico en cualquier punto se rechaza, nunca se sigue. No se usa
  `Path.resolve()` sobre rutas del usuario.
- Las escrituras son atómicas (archivo temporal + `rename` relativo al descriptor) con permisos
  0600; los directorios, 0700.
- Límites de tamaño por archivo, número de archivos y bytes totales del workspace.

Requiere `O_NOFOLLOW`, `O_DIRECTORY` y `dir_fd` (Linux/macOS, donde corre el backend). En otra
plataforma las funciones lanzan `WorkspaceUnavailableError` en vez de degradarse en silencio.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import secrets
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# Compartido solo con el grupo del backend: en Docker, ese grupo lo forman el backend (uid 10001)
# y el servicio ejecutor (uid 10002, docs/security/AGENT_EXECUTOR.md). La raíz solo permite
# atravesarla (0710): el grupo no puede listar los workspaces de otros proyectos.
_ROOT_MODE = 0o710
_DIR_MODE = 0o770
_FILE_MODE = 0o660
_MAX_ID_LENGTH = 200
MAX_PATH_CHARS = 512
MAX_DEPTH = 16
MAX_NAME_BYTES = 255
_TEMP_PREFIX = ".nexaro-tmp-"


class WorkspaceError(Exception):
    """Error base de los workspaces (el mensaje es apto para mostrar al usuario)."""


class WorkspacePathError(WorkspaceError):
    """Ruta no permitida: absoluta, con `..`, con caracteres de control o con un enlace."""


class WorkspaceNotFoundError(WorkspaceError):
    """El workspace o el elemento pedido no existe."""


class WorkspaceLimitError(WorkspaceError):
    """Supera el tamaño por archivo, el número de archivos o la cuota del workspace."""


class WorkspaceUnavailableError(WorkspaceError):
    """La plataforma no permite operar sin seguir enlaces simbólicos."""


@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 1024 * 1024
    quota_bytes: int = 50 * 1024 * 1024
    max_entries: int = 2000


@dataclass(frozen=True)
class Entry:
    name: str
    kind: str  # "file" | "dir" | "other" (enlaces simbólicos y especiales: no se siguen)
    size: int | None


def _flags() -> tuple[int, int]:
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if not nofollow or not directory or os.open not in os.supports_dir_fd:
        raise WorkspaceUnavailableError("Esta plataforma no permite workspaces confinados")
    return nofollow, directory


def workspace_key(owner_user_id: str, project_id: str) -> str:
    owner = owner_user_id.strip()
    project = project_id.strip()
    if not owner or not project:
        raise ValueError("Se requiere propietario y proyecto")
    if len(owner) > _MAX_ID_LENGTH or len(project) > _MAX_ID_LENGTH:
        raise ValueError("Identificador de propietario o proyecto demasiado largo")
    return hashlib.sha256(f"{owner}\0{project}".encode()).hexdigest()


def _checked_root(workspace_root: Path) -> Path:
    root = workspace_root.resolve(strict=True)  # la raíz es configuración del servidor
    if root == Path(root.anchor) or root == Path.home():
        raise ValueError("La raíz de workspaces no puede ser raíz del sistema ni home")
    metadata = os.lstat(root)
    if not stat.S_ISDIR(metadata.st_mode):
        raise ValueError("La raíz de workspaces debe ser un directorio")
    return root


def ensure_root(workspace_root: Path) -> Path:
    """Crea la raíz (0710) si no existe y comprueba que es un directorio real, no un enlace."""
    workspace_root.mkdir(mode=_ROOT_MODE, parents=True, exist_ok=True)
    if stat.S_ISLNK(os.lstat(workspace_root).st_mode):
        raise ValueError("La raíz de workspaces no puede ser un enlace simbólico")
    root = _checked_root(workspace_root)
    os.chmod(root, _ROOT_MODE)
    return root


def workspace_for_project(workspace_root: Path, owner_user_id: str, project_id: str) -> Path:
    """Crea/recupera el directorio privado (idempotente). Autorizar antes, en la API."""
    nofollow, directory = _flags()
    key = workspace_key(owner_user_id, project_id)
    root = _checked_root(workspace_root)
    flags = os.O_RDONLY | directory | nofollow
    root_fd = os.open(root, flags)
    try:
        with contextlib.suppress(FileExistsError):
            os.mkdir(key, mode=_DIR_MODE, dir_fd=root_fd)
        workspace_fd = os.open(key, flags, dir_fd=root_fd)
        try:
            if not stat.S_ISDIR(os.fstat(workspace_fd).st_mode):
                raise OSError("El workspace no es un directorio")
            os.fchmod(workspace_fd, _DIR_MODE)
        finally:
            os.close(workspace_fd)
    finally:
        os.close(root_fd)
    return root / key


def split_path(relative: str) -> list[str]:
    """Componentes de una ruta relativa del usuario. Rechaza todo lo que no sea un nombre
    corriente: absoluta, `.`/`..`, vacíos, `\\`, NUL y caracteres de control, prefijo temporal
    interno, demasiada profundidad o nombres demasiado largos. Una cadena vacía es la raíz."""
    if not isinstance(relative, str) or len(relative) > MAX_PATH_CHARS:
        raise WorkspacePathError("Ruta no permitida")
    if relative in ("", "/"):
        return []
    if relative.startswith("/") or "\\" in relative:
        raise WorkspacePathError("Ruta no permitida")
    parts = relative.rstrip("/").split("/")
    if len(parts) > MAX_DEPTH:
        raise WorkspacePathError("Ruta demasiado profunda")
    for part in parts:
        if part in ("", ".", "..") or part.startswith(_TEMP_PREFIX):
            raise WorkspacePathError("Ruta no permitida")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in part):
            raise WorkspacePathError("Ruta no permitida")
        if len(part.encode("utf-8", "surrogatepass")) > MAX_NAME_BYTES:
            raise WorkspacePathError("Nombre demasiado largo")
    return parts


class Workspace:
    """Operaciones de archivos dentro de un workspace ya autorizado. Cada llamada abre su
    propio descriptor y lo cierra: no hay estado compartido entre peticiones."""

    def __init__(self, path: Path, limits: Limits | None = None) -> None:
        self._path = path
        self.limits = limits or Limits()

    @classmethod
    def open(
        cls,
        workspace_root: Path,
        owner_user_id: str,
        project_id: str,
        *,
        create: bool,
        limits: Limits | None = None,
    ) -> Workspace:
        _flags()
        if create:
            return cls(workspace_for_project(workspace_root, owner_user_id, project_id), limits)
        root = _checked_root(workspace_root)
        path = root / workspace_key(owner_user_id, project_id)
        try:
            if not stat.S_ISDIR(os.lstat(path).st_mode):
                raise WorkspaceNotFoundError("Workspace no provisionado")
        except FileNotFoundError:
            raise WorkspaceNotFoundError("Workspace no provisionado") from None
        return cls(path, limits)

    # --- descriptores ---------------------------------------------------------------------

    @contextlib.contextmanager
    def _dir(self, parts: list[str], *, create: bool = False) -> Iterator[int]:
        """Descriptor del directorio `parts` recorriendo desde el workspace sin seguir enlaces."""
        nofollow, directory = _flags()
        flags = os.O_RDONLY | directory | nofollow
        try:
            fd = os.open(self._path, flags)
        except FileNotFoundError:
            raise WorkspaceNotFoundError("Workspace no provisionado") from None
        try:
            for part in parts:
                created = False
                if create:
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(part, mode=_DIR_MODE, dir_fd=fd)
                        created = True
                try:
                    child = os.open(part, flags, dir_fd=fd)
                except FileNotFoundError:
                    raise WorkspaceNotFoundError("No existe") from None
                except OSError as exc:
                    # ELOOP: es un enlace; ENOTDIR: es un archivo u otra cosa.
                    if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise WorkspacePathError("Ruta no permitida") from None
                    raise
                if created:
                    os.fchmod(child, _DIR_MODE)  # independiente de la umask del proceso
                os.close(fd)
                fd = child
            yield fd
        finally:
            os.close(fd)

    # --- lectura --------------------------------------------------------------------------

    def list_dir(self, relative: str = "") -> list[Entry]:
        entries: list[Entry] = []
        with self._dir(split_path(relative)) as fd:
            for item in os.scandir(fd):
                if item.name.startswith(_TEMP_PREFIX):
                    continue
                info = item.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    entries.append(Entry(item.name, "file", info.st_size))
                elif stat.S_ISDIR(info.st_mode):
                    entries.append(Entry(item.name, "dir", None))
                else:
                    entries.append(Entry(item.name, "other", None))
        return sorted(entries, key=lambda e: (e.kind != "dir", e.name))

    def read_file(self, relative: str) -> bytes:
        parts = split_path(relative)
        if not parts:
            raise WorkspacePathError("Indica un archivo")
        nofollow, _ = _flags()
        with self._dir(parts[:-1]) as parent:
            try:
                fd = os.open(parts[-1], os.O_RDONLY | nofollow | os.O_NONBLOCK, dir_fd=parent)
            except FileNotFoundError:
                raise WorkspaceNotFoundError("No existe") from None
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise WorkspacePathError("Ruta no permitida") from None
                raise
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode):
                    raise WorkspacePathError("No es un archivo")
                if info.st_size > self.limits.max_file_bytes:
                    raise WorkspaceLimitError("El archivo supera el tamaño máximo")
                chunks: list[bytes] = []
                remaining = self.limits.max_file_bytes + 1
                while remaining > 0 and (chunk := os.read(fd, min(65536, remaining))):
                    chunks.append(chunk)
                    remaining -= len(chunk)
                data = b"".join(chunks)
                if len(data) > self.limits.max_file_bytes:  # creció mientras se leía
                    raise WorkspaceLimitError("El archivo supera el tamaño máximo")
                return data
            finally:
                os.close(fd)

    def usage(self) -> tuple[int, int]:
        """(bytes, entradas) del workspace. Recorre con descriptores y sin seguir enlaces; se
        detiene al pasar el límite de entradas (el límite ya está superado)."""
        total_bytes = 0
        total_entries = 0
        nofollow, directory = _flags()
        flags = os.O_RDONLY | directory | nofollow
        with self._dir([]) as start:
            stack = [os.dup(start)]
            try:
                while stack:
                    fd = stack.pop()
                    try:
                        for item in os.scandir(fd):
                            total_entries += 1
                            if total_entries > self.limits.max_entries:
                                return total_bytes, total_entries
                            info = item.stat(follow_symlinks=False)
                            if stat.S_ISREG(info.st_mode):
                                total_bytes += info.st_size
                            elif stat.S_ISDIR(info.st_mode):
                                with contextlib.suppress(OSError):
                                    stack.append(os.open(item.name, flags, dir_fd=fd))
                    finally:
                        os.close(fd)
            finally:
                for fd in stack:
                    os.close(fd)
        return total_bytes, total_entries

    # --- escritura ------------------------------------------------------------------------

    def write_file(self, relative: str, data: bytes) -> None:
        """Crea o reemplaza un archivo regular de forma atómica, creando las carpetas que
        falten. No sustituye directorios ni sigue enlaces (un enlace en el destino se
        reemplaza por el archivo, nunca se escribe a través de él)."""
        parts = split_path(relative)
        if not parts:
            raise WorkspacePathError("Indica un archivo")
        if len(data) > self.limits.max_file_bytes:
            raise WorkspaceLimitError("El archivo supera el tamaño máximo")
        used_bytes, entries = self.usage()
        if entries + len(parts) > self.limits.max_entries:
            raise WorkspaceLimitError("El workspace tiene demasiados archivos")
        previous = self._existing_size(parts)
        if used_bytes - previous + len(data) > self.limits.quota_bytes:
            raise WorkspaceLimitError("Se supera la cuota del workspace")
        nofollow, _ = _flags()
        with self._dir(parts[:-1], create=True) as parent:
            with contextlib.suppress(FileNotFoundError):
                if stat.S_ISDIR(os.stat(parts[-1], dir_fd=parent, follow_symlinks=False).st_mode):
                    raise WorkspacePathError("Ya existe una carpeta con ese nombre")
            temp = f"{_TEMP_PREFIX}{secrets.token_hex(8)}"
            fd = os.open(
                temp,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | nofollow,
                _FILE_MODE,
                dir_fd=parent,
            )
            try:
                os.fchmod(fd, _FILE_MODE)  # independiente de la umask del proceso
                view = memoryview(data)
                while view:
                    written = os.write(fd, view)
                    view = view[written:]
                os.fsync(fd)
            except BaseException:
                os.close(fd)
                with contextlib.suppress(OSError):
                    os.unlink(temp, dir_fd=parent)
                raise
            os.close(fd)
            try:
                os.replace(temp, parts[-1], src_dir_fd=parent, dst_dir_fd=parent)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(temp, dir_fd=parent)
                raise

    def _existing_size(self, parts: list[str]) -> int:
        try:
            with self._dir(parts[:-1]) as parent:
                info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                return info.st_size if stat.S_ISREG(info.st_mode) else 0
        except (WorkspaceNotFoundError, FileNotFoundError, WorkspacePathError):
            return 0

    def delete(self, relative: str) -> None:
        """Borra un archivo, un enlace (sin tocar su destino) o una carpeta VACÍA."""
        parts = split_path(relative)
        if not parts:
            raise WorkspacePathError("No se puede borrar la raíz del workspace")
        with self._dir(parts[:-1]) as parent:
            try:
                info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                raise WorkspaceNotFoundError("No existe") from None
            if stat.S_ISDIR(info.st_mode):
                try:
                    os.rmdir(parts[-1], dir_fd=parent)
                except OSError as exc:
                    if exc.errno in (errno.ENOTEMPTY, errno.EEXIST):
                        raise WorkspacePathError("La carpeta no está vacía") from None
                    raise
            else:
                os.unlink(parts[-1], dir_fd=parent)
