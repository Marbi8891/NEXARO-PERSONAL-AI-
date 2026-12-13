"""Tamaño de la base con ficheros `-wal`/`-shm` que SQLite crea y borra en cualquier momento."""

from pathlib import Path

import pytest

from nexaro_api import system_status


def test_missing_file_counts_as_zero(tmp_path: Path) -> None:
    present = tmp_path / "nexaro.db"
    present.write_bytes(b"x" * 10)
    assert system_status._file_size(present) == 10
    assert system_status._file_size(tmp_path / "nexaro.db-wal") == 0


def test_file_removed_between_check_and_stat_is_not_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La carrera real: el fichero existía al mirar y ya no al leer su tamaño (checkpoint)."""
    wal = tmp_path / "nexaro.db-wal"

    def vanished(self: Path, **_: object) -> object:
        raise FileNotFoundError(str(self))

    monkeypatch.setattr(Path, "exists", lambda self, **_: True)
    monkeypatch.setattr(Path, "stat", vanished)
    assert system_status._file_size(wal) == 0
