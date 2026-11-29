"""Almacenamiento común de archivos (ADR-0030)."""

from nexaro_core.files.service import (
    MAX_FILES_PER_USER,
    SOURCES,
    TYPES,
    FileStorageError,
    FileTooLargeError,
    InvalidFileError,
    QuotaExceededError,
    StoredFileNotFoundError,
    UnsupportedFileTypeError,
    delete_file,
    get_file,
    list_files,
    read_file,
    store_file,
    update_file,
    usage,
)

__all__ = [
    "MAX_FILES_PER_USER",
    "SOURCES",
    "TYPES",
    "FileStorageError",
    "FileTooLargeError",
    "InvalidFileError",
    "QuotaExceededError",
    "StoredFileNotFoundError",
    "UnsupportedFileTypeError",
    "delete_file",
    "get_file",
    "list_files",
    "read_file",
    "store_file",
    "update_file",
    "usage",
]
