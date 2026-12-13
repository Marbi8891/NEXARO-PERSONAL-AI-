"""Lectura segura de ZIP para importar archivos al almacenamiento común (ADR-0030)."""
from __future__ import annotations

import io
import stat
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from nexaro_core.files.service import EXTENSIONS, MAX_NAME

MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 500
MAX_NESTING = 2


class InvalidArchiveError(ValueError):
    """El ZIP está dañado, cifrado o supera los límites de seguridad."""


@dataclass(frozen=True)
class ArchiveEntry:
    name: str
    mime_type: str
    data: bytes


@dataclass(frozen=True)
class ArchiveResult:
    entries: tuple[ArchiveEntry, ...]
    skipped: int
    expanded_bytes: int


def _safe_parts(raw_name: str) -> tuple[str, ...] | None:
    name = raw_name.replace("\\", "/")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    if path.parts and ":" in path.parts[0]:
        return None
    return tuple(part for part in path.parts if part)


def _display_name(parts: tuple[str, ...]) -> str:
    # El almacenamiento actual no tiene una columna de carpetas. Se conserva la jerarquía
    # en el nombre visible, sin introducir separadores de ruta ni cambios de esquema.
    value = " — ".join(parts)
    return value[-MAX_NAME:]


def _read_bounded(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    output = io.BytesIO()
    total = 0
    with archive.open(info) as source:
        while chunk := source.read(min(64 * 1024, limit + 1 - total)):
            total += len(chunk)
            if total > limit:
                raise InvalidArchiveError("Una entrada ZIP supera el límite permitido")
            output.write(chunk)
    return output.getvalue()


def inspect_archive(data: bytes, *, max_file_bytes: int) -> ArchiveResult:
    if not data or len(data) > MAX_ARCHIVE_BYTES:
        raise InvalidArchiveError("El ZIP está vacío o supera el límite de 100 MB")

    entries: list[ArchiveEntry] = []
    skipped = 0
    expanded = 0
    seen = 0

    def visit(payload: bytes, prefix: tuple[str, ...], depth: int) -> None:
        nonlocal skipped, expanded, seen
        try:
            archive = zipfile.ZipFile(io.BytesIO(payload))
        except (zipfile.BadZipFile, OSError):
            raise InvalidArchiveError("El archivo ZIP no es válido") from None

        with archive:
            for info in archive.infolist():
                seen += 1
                if seen > MAX_ENTRIES:
                    raise InvalidArchiveError(f"El ZIP supera el máximo de {MAX_ENTRIES} entradas")
                if info.is_dir():
                    continue
                if (
                    "__MACOSX/" in info.filename
                    or PurePosixPath(info.filename).name.startswith("._")
                ):
                    skipped += 1
                    continue
                parts = _safe_parts(info.filename)
                if not parts:
                    skipped += 1
                    continue
                mode = info.external_attr >> 16
                file_type = stat.S_IFMT(mode)
                if file_type not in {0, stat.S_IFREG}:
                    skipped += 1
                    continue
                if info.flag_bits & 0x1:
                    raise InvalidArchiveError("No se admiten archivos ZIP cifrados")
                expanded += info.file_size
                if expanded > MAX_EXPANDED_BYTES:
                    raise InvalidArchiveError("El contenido descomprimido supera 200 MB")
                full_parts = prefix + parts
                suffix = PurePosixPath(parts[-1]).suffix.lower()

                if suffix == ".zip":
                    if depth >= MAX_NESTING:
                        skipped += 1
                        continue
                    try:
                        nested_limit = MAX_EXPANDED_BYTES - expanded + info.file_size
                        nested = _read_bounded(archive, info, nested_limit)
                    except (RuntimeError, zipfile.BadZipFile, OSError):
                        raise InvalidArchiveError("No se ha podido leer un ZIP interno") from None
                    visit(nested, full_parts[:-1], depth + 1)
                    continue

                mime_type = EXTENSIONS.get(suffix)
                if mime_type is None:
                    skipped += 1
                    continue
                if info.file_size <= 0 or info.file_size > max_file_bytes:
                    skipped += 1
                    continue
                try:
                    content = _read_bounded(archive, info, max_file_bytes)
                except (RuntimeError, zipfile.BadZipFile, OSError):
                    raise InvalidArchiveError("Uno de los archivos del ZIP está dañado") from None
                if len(content) != info.file_size:
                    raise InvalidArchiveError("El tamaño declarado de una entrada ZIP no coincide")
                entries.append(ArchiveEntry(_display_name(full_parts), mime_type, content))

    visit(data, (), 0)
    if not entries:
        raise InvalidArchiveError("El ZIP no contiene archivos compatibles y válidos")
    return ArchiveResult(tuple(entries), skipped, expanded)
