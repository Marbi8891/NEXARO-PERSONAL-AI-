"""Copias de seguridad (BACKUP_RESTORE.md): el helper que corre en el contenedor y las garantías
estáticas de los scripts de PowerShell. La prueba completa con Docker es
scripts/test_backup_restore.ps1 (resultado en BACKUP_RESTORE.md)."""

import base64
import importlib.util
import json
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
_spec = importlib.util.spec_from_file_location(
    "nexaro_backup_helper", SCRIPTS / "backup" / "nexaro_backup_helper.py"
)
assert _spec is not None and _spec.loader is not None
helper = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(helper)

PS_SCRIPTS = [
    SCRIPTS / "backup_nexaro.ps1",
    SCRIPTS / "restore_nexaro.ps1",
    SCRIPTS / "verify_backup.ps1",
    SCRIPTS / "register_backup_task.ps1",
    SCRIPTS / "test_backup_restore.ps1",
    SCRIPTS / "backup" / "common.ps1",
    SCRIPTS / "remote_access.ps1",
    SCRIPTS / "smoke_isolated.ps1",
]


def _live_db(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode = WAL")
    db.execute("CREATE TABLE users (id TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO schema_migrations VALUES (1, 'baseline'), (2, 'platform')")
    db.executemany("INSERT INTO users VALUES (?)", [(f"u{i}",) for i in range(50)])
    db.commit()
    return db


def test_snapshot_is_consistent_while_a_writer_holds_uncommitted_changes(tmp_path: Path) -> None:
    live = _live_db(tmp_path / "nexaro.db")
    live.execute("BEGIN IMMEDIATE")
    live.execute("INSERT INTO users VALUES ('sin-confirmar')")
    report = helper.snapshot(tmp_path / "nexaro.db", tmp_path / "copia.db")
    live.rollback()
    live.close()
    assert report["integrity"] == "ok"
    assert report["counts"]["users"] == 50  # lo no confirmado no entra en la copia
    assert report["schema_version"] == 2
    copy = sqlite3.connect(tmp_path / "copia.db")
    assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # archivo autónomo
    copy.close()


def test_snapshot_never_overwrites_and_leaves_the_source_untouched(tmp_path: Path) -> None:
    _live_db(tmp_path / "nexaro.db").close()
    source_bytes = (tmp_path / "nexaro.db").read_bytes()
    (tmp_path / "copia.db").write_bytes(b"copia anterior")
    with pytest.raises(SystemExit, match="ya existe"):
        helper.snapshot(tmp_path / "nexaro.db", tmp_path / "copia.db")
    assert (tmp_path / "copia.db").read_bytes() == b"copia anterior"
    assert (tmp_path / "nexaro.db").read_bytes() == source_bytes


def test_inspect_detects_a_corrupted_copy(tmp_path: Path) -> None:
    _live_db(tmp_path / "nexaro.db").close()
    helper.snapshot(tmp_path / "nexaro.db", tmp_path / "copia.db")
    data = bytearray((tmp_path / "copia.db").read_bytes())
    for page in (1, 2):  # cabeceras b-tree de las páginas de las tablas (tras la página 0)
        data[4096 * page : 4096 * page + 12] = b"\xff" * 12
    (tmp_path / "copia.db").write_bytes(bytes(data))
    try:
        report = helper.inspect(tmp_path / "copia.db", immutable=True)
        assert report["integrity"] != "ok"
    except sqlite3.DatabaseError:
        pass  # también es una detección: la copia no se puede usar


def test_remove_only_deletes_its_own_temporary_snapshots(tmp_path: Path) -> None:
    live = tmp_path / "nexaro.db"
    live.write_bytes(b"base viva")
    with pytest.raises(SystemExit, match="se niega"):
        helper.main(["remove", str(live)])
    assert live.exists()
    temp = tmp_path / ".nexaro-backup-20261123-030000.db"
    temp.write_bytes(b"x")
    assert helper.main(["remove", str(temp)]) == 0 and not temp.exists()


def test_status_write_is_atomic_json(tmp_path: Path) -> None:
    payload = base64.b64encode(json.dumps({"ok": True, "name": "ñ"}).encode()).decode()
    assert helper.main(["status-write", str(tmp_path / "s.json"), payload]) == 0
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8")) == {
        "name": "ñ",
        "ok": True,
    }


def test_helper_is_ascii_so_powershell_can_pipe_it() -> None:
    (SCRIPTS / "backup" / "nexaro_backup_helper.py").read_bytes().decode("ascii")


def test_helper_cli_runs_with_the_standard_library_only(tmp_path: Path) -> None:
    _live_db(tmp_path / "nexaro.db").close()
    proc = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-I",
            str(SCRIPTS / "backup" / "nexaro_backup_helper.py"),
            "inspect",
            str(tmp_path / "nexaro.db"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["counts"]["users"] == 50


@pytest.mark.parametrize("script", PS_SCRIPTS, ids=lambda p: p.name)
def test_powershell_scripts_are_never_destructive(script: Path) -> None:
    raw = script.read_text(encoding="utf-8-sig")
    # Solo el código: los comentarios explican precisamente lo que NO se hace.
    text = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"compose\s+down", text)
    assert "--volumes" not in text and " prune" not in text
    if script.name not in ("test_backup_restore.ps1", "smoke_isolated.ps1"):
        assert "volume rm" not in text  # solo las pruebas borran SUS volúmenes temporales
    assert script.read_bytes().startswith(b"\xef\xbb\xbf")  # UTF-8 con BOM: PowerShell 5.1


@pytest.mark.parametrize(
    ("name", "prefix"),
    [("test_backup_restore.ps1", "nexaro-bkptest-*"), ("smoke_isolated.ps1", "nexaro-smoke-*")],
)
def test_only_the_tests_remove_volumes_and_only_their_own_labelled_ones(
    name: str, prefix: str
) -> None:
    text = (SCRIPTS / name).read_text(encoding="utf-8-sig")
    assert 'docker volume ls -q --filter "label=nexaro.test=$run"' in text
    assert f"if ($v -like '{prefix}')" in text
    assert (
        "nexaro-personal-ai_nexaro_data" not in text.split(".DESCRIPTION", 1)[1].split("#>", 1)[1]
    )


def test_backups_refuse_a_destination_inside_the_repository() -> None:
    common = (SCRIPTS / "backup" / "common.ps1").read_text(encoding="utf-8-sig")
    backup = (SCRIPTS / "backup_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "function Assert-OutsideRepo" in common and "Assert-OutsideRepo $BackupRoot" in backup


def test_restore_defaults_to_a_new_volume_and_guards_the_live_one() -> None:
    text = (SCRIPTS / "restore_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "nexaro-restore-$stamp" in text
    assert "-Yes no se admite para el volumen real" in text
    assert "Reason pre-restore" in text  # copia del estado actual antes de sustituirlo
    assert "os.replace(db, '/data/nexaro.replaced-" in text  # la base anterior no se borra


def test_scheduled_task_is_a_dry_run_unless_asked() -> None:
    text = (SCRIPTS / "register_backup_task.ps1").read_text(encoding="utf-8-sig")
    assert text.index("if (-not $Register)") < text.index("Register-ScheduledTask")


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="sin PowerShell 7")
@pytest.mark.parametrize("script", PS_SCRIPTS, ids=lambda p: p.name)
def test_powershell_scripts_parse(script: Path) -> None:
    command = (
        "$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{script}',[ref]$null,[ref]$e); "
        "if ($e) { $e | ForEach-Object { $_.Message }; exit 1 }"
    )
    proc = subprocess.run(  # noqa: S603
        [shutil.which("pwsh") or "pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_remote_access_never_uses_funnel_and_needs_apply() -> None:
    text = (SCRIPTS / "remote_access.ps1").read_text(encoding="utf-8-sig")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    # El script nunca EJECUTA funnel (solo lo detecta y aconseja desactivarlo).
    assert not re.search(r"&\s*\$ts\s+funnel", code)
    assert "if (-not $Apply)" in code
    assert code.index("if (-not $Apply)") < code.index("& $ts serve --bg")
    assert "127.0.0.1:$LocalPort" in code  # se publica el puerto de loopback, nunca 0.0.0.0


def test_cold_snapshot_of_a_cleanly_closed_wal_database_creates_no_side_files(
    tmp_path: Path,
) -> None:
    """Regresión (copia real del 2026-11-23): con el backend parado la base WAL no tiene -shm y en
    un volumen de solo lectura SQLite no puede crearlo. En modo inmutable no se crea nada junto
    al origen."""
    _live_db(tmp_path / "nexaro.db").close()
    assert not (tmp_path / "nexaro.db-shm").exists()
    report = helper.snapshot(tmp_path / "nexaro.db", tmp_path / "copia.db", source_immutable=True)
    assert report["integrity"] == "ok" and report["counts"]["users"] == 50
    assert not (tmp_path / "nexaro.db-shm").exists()
    assert not (tmp_path / "nexaro.db-wal").exists()


def test_cold_backups_use_immutable_mode_only_on_the_read_only_volume() -> None:
    text = (SCRIPTS / "backup_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "'/backup/nexaro.db', '--immutable')" in text
    assert '"${Volume}:/data:ro"' in text  # el modo inmutable solo con el volumen en solo lectura
    hot = text.split("if ($running) {", 1)[1].split("} else {", 1)[0]
    assert "--immutable" not in hot  # con la app en marcha, nunca


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="sin PowerShell 7")
@pytest.mark.parametrize(("image_exists", "expected"), [(True, "sha256:viva"), (False, "respaldo")])
def test_backups_fall_back_when_the_running_container_image_is_gone(
    image_exists: bool, expected: str
) -> None:
    """Regresión (2026-11-23): el contenedor seguía en marcha pero su imagen ya no existía y la
    copia fallaba («No such image»). Docker se sustituye por una función."""
    inspect_code = 0 if image_exists else 1
    command = (
        f". '{SCRIPTS / 'backup' / 'common.ps1'}'; "
        "function docker { "
        f"if ($args[0] -eq 'image') {{ $global:LASTEXITCODE = {inspect_code} }} "
        "else { $global:LASTEXITCODE = 0; if ($args[0] -eq 'inspect') { 'sha256:viva' } } }; "
        "Get-ContainerImage 'nexaro-backend' 'respaldo'"
    )
    proc = subprocess.run(  # noqa: S603
        [shutil.which("pwsh") or "pwsh", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == expected


# --- workspaces de agentes (decisión 2026-12-07: entran en los backups; nada se borra) --------


def _workspaces(root: Path) -> Path:
    key = "a" * 64
    (root / key / "src").mkdir(parents=True)
    (root / key / "src" / "app.py").write_text("print('hola')\n")
    (root / key / "notas.txt").write_text("x" * 1000)
    (root / key / "link").symlink_to("src/app.py")
    (root / ("b" * 64)).mkdir()
    return root


def test_workspaces_archive_round_trip_keeps_content_and_m1_modes(tmp_path: Path) -> None:
    source = _workspaces(tmp_path / "src")
    counts = helper.archive(source, tmp_path / "workspaces.tar.gz")
    assert counts == {"files": 2, "dirs": 3, "symlinks": 1, "bytes": 1014}
    report = helper.inspect_archive(tmp_path / "workspaces.tar.gz")
    assert report["safe"] and report["entries"] == 6 and report["bytes"] == 1014
    restored = tmp_path / "restored"
    restored.mkdir(mode=0o710)
    result = helper.restore_workspaces(tmp_path / "workspaces.tar.gz", restored, "20261207-010000")
    assert result["moved_aside"] == 0 and result["skipped"] == 0
    ws = restored / ("a" * 64)
    assert (ws / "src" / "app.py").read_text() == "print('hola')\n"
    assert (ws / "link").is_symlink() and (ws / "link").readlink() == Path("src/app.py")
    assert (ws / "src").stat().st_mode & 0o777 == 0o770
    assert (ws / "notas.txt").stat().st_mode & 0o777 == 0o660
    assert (restored / ("b" * 64)).is_dir()


def test_archive_never_overwrites_and_skips_special_files(tmp_path: Path) -> None:
    import os

    source = _workspaces(tmp_path / "src")
    os.mkfifo(source / ("a" * 64) / "fifo")
    dest = tmp_path / "w.tar.gz"
    assert helper.archive(source, dest)["files"] == 2  # el FIFO no entra
    with pytest.raises(SystemExit):
        helper.archive(source, dest)


def test_restore_moves_existing_workspaces_aside_and_deletes_nothing(tmp_path: Path) -> None:
    helper.archive(_workspaces(tmp_path / "src"), tmp_path / "w.tar.gz")
    live = tmp_path / "live"
    (live / ("c" * 64)).mkdir(parents=True)
    (live / ("c" * 64) / "trabajo.txt").write_text("no se pierde")
    result = helper.restore_workspaces(tmp_path / "w.tar.gz", live, "20261207-020000")
    assert result["moved_aside"] == 1
    aside = live / ".replaced-20261207-020000" / ("c" * 64) / "trabajo.txt"
    assert aside.read_text() == "no se pierde"
    assert (live / ("a" * 64) / "src" / "app.py").exists()
    with pytest.raises(FileExistsError):  # nunca mezcla dos restauraciones con el mismo sello
        helper.restore_workspaces(tmp_path / "w.tar.gz", live, "20261207-020000")


def test_unsafe_archive_is_rejected_before_touching_the_destination(tmp_path: Path) -> None:
    import io
    import tarfile

    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as tar:
        info = tarfile.TarInfo("../fuera.txt")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"no"))
    assert helper.inspect_archive(evil)["safe"] is False
    live = tmp_path / "live"
    (live / ("c" * 64)).mkdir(parents=True)
    with pytest.raises(SystemExit):
        helper.restore_workspaces(evil, live, "20261207-030000")
    assert not (tmp_path / "fuera.txt").exists()
    assert (live / ("c" * 64)).is_dir() and not any(live.glob(".replaced-*"))


def test_symlink_pointing_outside_is_skipped_on_restore(tmp_path: Path) -> None:
    source = tmp_path / "src"
    (source / ("a" * 64)).mkdir(parents=True)
    (source / ("a" * 64) / "escape").symlink_to("/etc/passwd")
    helper.archive(source, tmp_path / "w.tar.gz")
    restored = tmp_path / "restored"
    restored.mkdir()
    result = helper.restore_workspaces(tmp_path / "w.tar.gz", restored, "20261207-040000")
    assert result["skipped"] == 1
    assert not (restored / ("a" * 64) / "escape").exists()


def test_backup_script_includes_the_workspaces_volume_and_restore_handles_it() -> None:
    backup = (SCRIPTS / "backup_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "nexaro-personal-ai_nexaro_workspaces" in backup
    assert "'archive', '/workspaces', '/backup/workspaces.tar.gz'" in backup
    assert "${WorkspacesVolume}:/workspaces:ro" in backup  # el volumen vivo, en solo lectura
    verify = (SCRIPTS / "verify_backup.ps1").read_text(encoding="utf-8-sig")
    assert "'inspect-archive', '/backup/workspaces.tar.gz'" in verify
    restore = (SCRIPTS / "restore_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "'restore-workspaces'" in restore and "nexaro-restore-$stamp-workspaces" in restore


# --- datasets de entrenamiento (decisión 2026-12-20: entran en todas las copias) -----------------


def test_optional_archive_of_a_missing_folder_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dest = tmp_path / "training.tar.gz"
    assert helper.main(["archive", str(tmp_path / "no-existe"), str(dest), "--optional"]) == 0
    assert json.loads(capsys.readouterr().out) == {"present": False}
    assert not dest.exists()
    # una opción desconocida es un error de uso (y no archiva nada)
    assert helper.main(["archive", str(tmp_path / "x"), str(dest), "--otro"]) == 2
    assert not dest.exists()


def test_training_archive_round_trip_creates_the_root_with_backend_only_modes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "training"
    (source / "datasets" / "d1").mkdir(parents=True)
    (source / "datasets" / "d1" / "v0001-abc.jsonl").write_text('{"messages":[]}\n')
    (source / "datasets" / "d1" / "v0001-abc.manifest.json").write_text("{}\n")
    archive = tmp_path / "training.tar.gz"
    assert helper.main(["archive", str(source), str(archive), "--optional"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report == {"present": True, "files": 2, "dirs": 2, "symlinks": 0, "bytes": 19}

    data = tmp_path / "data"
    data.mkdir()
    assert (
        helper.main(["restore-training", str(archive), str(data / "training"), "20261220-1"]) == 0
    )
    restored = data / "training" / "datasets" / "d1"
    assert (restored / "v0001-abc.jsonl").read_text() == '{"messages":[]}\n'
    assert restored.stat().st_mode & 0o777 == 0o750
    assert (restored / "v0001-abc.jsonl").stat().st_mode & 0o777 == 0o640


def test_training_restore_moves_existing_datasets_aside(tmp_path: Path) -> None:
    source = tmp_path / "src"
    (source / "datasets" / "nuevo").mkdir(parents=True)
    (source / "datasets" / "nuevo" / "v1.jsonl").write_text("{}\n")
    helper.archive(source, tmp_path / "t.tar.gz")
    live = tmp_path / "training"
    (live / "datasets" / "viejo").mkdir(parents=True)
    (live / "datasets" / "viejo" / "v1.jsonl").write_text("no se pierde")
    result = helper.restore_training(tmp_path / "t.tar.gz", live, "20261220-2")
    assert result["moved_aside"] == 1
    assert (live / ".replaced-20261220-2" / "datasets" / "viejo" / "v1.jsonl").read_text() == (
        "no se pierde"
    )
    assert (live / "datasets" / "nuevo" / "v1.jsonl").exists()


def test_backup_verify_and_restore_handle_the_training_datasets() -> None:
    backup = (SCRIPTS / "backup_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "'archive', '/data/training', '/backup/training.tar.gz', '--optional'" in backup
    assert '"${Volume}:/data:ro"' in backup  # el volumen vivo, en solo lectura
    assert "training = $training" in backup
    verify = (SCRIPTS / "verify_backup.ps1").read_text(encoding="utf-8-sig")
    assert "'inspect-archive', '/backup/training.tar.gz'" in verify
    restore = (SCRIPTS / "restore_nexaro.ps1").read_text(encoding="utf-8-sig")
    assert "'restore-training', '/backup/training.tar.gz', '/data/training'" in restore
    e2e = (SCRIPTS / "test_backup_restore.ps1").read_text(encoding="utf-8-sig")
    assert "datasets-recuperados" in e2e
