"""Resolución de workspaces confinados por usuario y proyecto.

Los identificadores externos nunca se usan como segmentos de ruta. Cada pareja
propietario/proyecto se asigna a un directorio opaco con permisos restrictivos.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

_WORKSPACE_MODE = 0o700
_MAX_ID_LENGTH = 200


def _workspace_key(owner_user_id: str, project_id: str) -> str:
    owner = owner_user_id.strip()
    project = project_id.strip()
    if not owner or not project:
        raise ValueError("Se requiere propietario y proyecto")
    if len(owner) > _MAX_ID_LENGTH or len(project) > _MAX_ID_LENGTH:
        raise ValueError("Identificador de propietario o proyecto demasiado largo")
    return hashlib.sha256(f"{owner}\0{project}".encode("utf-8")).hexdigest()


def workspace_for_project(
    workspace_root: Path, owner_user_id: str, project_id: str
) -> Path:
    """Crea/recupera un directorio privado para un usuario y proyecto.

    El directorio se abre relativo a un descriptor del root, sin seguir symlinks.
    Si la plataforma no ofrece O_NOFOLLOW/O_DIRECTORY, la operación falla cerrada.
    La autorización de que el proyecto pertenece al usuario debe realizarse antes,
    consultando la base de datos; esta función no sustituye esa comprobación.
    """
    key = _workspace_key(owner_user_id, project_id)
    root = workspace_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("La raíz de workspaces debe ser un directorio")
    if root == Path(root.anchor) or root == Path.home():
        raise ValueError("La raíz de workspaces no puede ser raíz del sistema ni home")

    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if not nofollow or not directory:
        raise OSError("La plataforma no permite abrir workspaces sin seguir symlinks")

    flags = os.O_RDONLY | directory | nofollow
    root_fd = os.open(root, flags)
    try:
        try:
            os.mkdir(key, mode=_WORKSPACE_MODE, dir_fd=root_fd)
        except FileExistsError:
            pass

        workspace_fd = os.open(key, flags, dir_fd=root_fd)
        try:
            metadata = os.fstat(workspace_fd)
            if not stat.S_ISDIR(metadata.st_mode):
                raise OSError("El workspace no es un directorio")
            os.fchmod(workspace_fd, _WORKSPACE_MODE)
        finally:
            os.close(workspace_fd)
    finally:
        os.close(root_fd)

    workspace = root / key
    # Verifica que el nombre esperado sigue resolviendo al mismo directorio.
    # El ejecutor debe seguir usando operaciones relativas a descriptores para
    # protegerse frente a renames concurrentes durante futuras ejecuciones.
    if workspace.resolve(strict=True) != workspace:
        raise OSError("El workspace resuelto no coincide con su ruta confinada")
    return workspace
