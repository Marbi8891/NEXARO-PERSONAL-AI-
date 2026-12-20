"""Helper of the NEXARO backup scripts (BACKUP_RESTORE.md). Standard library only.

It runs INSIDE a container of the backend image (the PowerShell scripts pipe it through stdin with
`docker exec -i ... python - <command>` or `docker run -i ... python - <command>`), so the Windows
host needs neither Python nor sqlite3. It can also be imported by the tests.

    snapshot SRC DST [--immutable]  consistent copy (SQLite backup API; safe with the app running);
                              --immutable ONLY with the backend stopped and the volume read-only
    inspect PATH [--immutable] JSON: integrity, foreign keys, schema version and row counts
    status-write PATH B64     writes the backup status (base64-encoded JSON) for the ops panel
    remove PATH               deletes a temporary snapshot created by `snapshot` (name-checked)
    archive SRC DST [--optional]
                              tar.gz of SRC (read-only); never overwrites DST. With --optional a
                              missing SRC is not an error: prints {"present": false}, writes nothing
    inspect-archive PATH      JSON: entries, sizes, and whether every entry is safe to extract
    restore-workspaces ARCHIVE ROOT STAMP
                              extracts into ROOT. Anything already there is MOVED to
                              ROOT/.replaced-STAMP; nothing is deleted. The M1 modes are
                              re-applied (dirs 0770, files 0660)
    restore-training ARCHIVE ROOT STAMP
                              same for the training datasets (decision 2026-12-20): ROOT is
                              created if missing; dirs 0750, files 0640 (only the backend uid)

It never modifies SRC: `snapshot` only reads it; `inspect --immutable` opens the file read-only and
without locks (only for copies or for a database nobody is writing to).
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import sys
import tarfile
from pathlib import Path
from typing import Any

COUNTED_TABLES = (
    "users",
    "sessions",
    "conversations",
    "messages",
    "organizations",
    "memberships",
    "documents",
    "document_chunks",
    "api_keys",
    "expenses",
    "audit_events",
)


def snapshot(source: Path, destination: Path, *, source_immutable: bool = False) -> dict[str, Any]:
    """Online copy (sqlite3 backup API). Refuses to overwrite an existing destination.

    source_immutable: ONLY when nobody can be writing (backend stopped, volume mounted read-only).
    A WAL database closed cleanly has no -shm file and SQLite cannot create one on a read-only
    mount ("unable to open database file"); immutable mode reads the file as-is, without locks.
    """
    if not source.is_file():
        raise SystemExit(f"no existe la base de datos {source}")
    if destination.exists():
        raise SystemExit(f"el destino ya existe: {destination}")
    flags = "mode=ro&immutable=1" if source_immutable else "mode=ro"
    src = sqlite3.connect(f"file:{source.as_posix()}?{flags}", uri=True, timeout=30)
    try:
        dst = sqlite3.connect(destination)
        try:
            src.backup(dst)
            # The copy is a standalone file: no WAL that could be lost when copying it.
            dst.execute("PRAGMA journal_mode = DELETE")
        finally:
            dst.close()
    finally:
        src.close()
    return inspect(destination, immutable=True)


def inspect(path: Path, *, immutable: bool = False) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"no existe {path}")
    flags = "mode=ro&immutable=1" if immutable else "mode=ro"
    db = sqlite3.connect(f"file:{path.as_posix()}?{flags}", uri=True, timeout=30)
    try:
        integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
        fk_errors = len(db.execute("PRAGMA foreign_key_check").fetchall())
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = None
        migrations: list[str] = []
        if "schema_migrations" in tables:
            rows = db.execute("SELECT version, name FROM schema_migrations ORDER BY version")
            migrations = [f"{v}:{n}" for v, n in rows]
            version = int(migrations[-1].split(":", 1)[0]) if migrations else None
        counts = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608  # nosec B608 - fixed table names
            for table in COUNTED_TABLES
            if table in tables
        }
    finally:
        db.close()
    return {
        "integrity": "ok" if integrity == ["ok"] else "; ".join(integrity[:5]),
        "foreign_key_errors": fk_errors,
        "schema_version": version,
        "migrations": migrations,
        "counts": counts,
        "size_bytes": path.stat().st_size,
    }


def status_write(path: Path, payload_b64: str) -> None:
    # Base64: PowerShell 5.1 mangles double quotes in arguments to native programs.
    data = json.loads(base64.b64decode(payload_b64).decode("utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("el estado debe ser un objeto JSON")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


# --- agent workspaces (APEX M1; decision 2026-12-07: they are part of every backup) ----------

DIR_MODE, FILE_MODE = 0o770, 0o660  # same as products/agent_runtime/workspaces.py
_SAFE_TYPES = (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE)


def archive(source: Path, destination: Path) -> dict[str, Any]:
    if destination.exists():
        raise SystemExit(f"{destination} ya existe: no se sobrescribe")
    partial = destination.with_name(destination.name + ".partial")
    counts = {"files": 0, "dirs": 0, "symlinks": 0, "bytes": 0}
    with tarfile.open(partial, "w:gz") as tar:
        for current, dirs, files in os.walk(source, followlinks=False):
            dirs.sort()
            for name in sorted(dirs) + sorted(files):
                path = Path(current, name)
                info = tar.gettarinfo(str(path), arcname=str(path.relative_to(source)))
                if info.issym():
                    counts["symlinks"] += 1
                elif info.isdir():
                    counts["dirs"] += 1
                elif info.isfile():
                    counts["files"] += 1
                    counts["bytes"] += info.size
                else:
                    continue  # FIFOs, sockets, devices: never part of a workspace backup
                if info.isfile():
                    with open(path, "rb") as handle:
                        tar.addfile(info, handle)
                else:
                    tar.addfile(info)
    os.replace(partial, destination)
    return counts


def _member_problem(member: tarfile.TarInfo) -> str | None:
    name = member.name
    if name.startswith("/") or ".." in Path(name).parts or "\\" in name or "\x00" in name:
        return "ruta fuera del destino"
    if member.type not in _SAFE_TYPES:
        return "tipo de entrada no permitido"
    return None


def inspect_archive(path: Path) -> dict[str, Any]:
    entries, total, problems = 0, 0, []
    with tarfile.open(path, "r:gz") as tar:
        for member in tar:
            entries += 1
            total += member.size if member.isfile() else 0
            problem = _member_problem(member)
            if problem:
                problems.append(f"{member.name}: {problem}")
    return {"entries": entries, "bytes": total, "safe": not problems, "problems": problems[:20]}


def restore_workspaces(archive_path: Path, root: Path, stamp: str) -> dict[str, Any]:
    return restore_tree(archive_path, root, stamp, DIR_MODE, FILE_MODE)


# --- training datasets (ADR-TRAIN-001 D5; decision 2026-12-20: part of every backup) ----------

TRAINING_DIR_MODE, TRAINING_FILE_MODE = 0o750, 0o640


def restore_training(archive_path: Path, root: Path, stamp: str) -> dict[str, Any]:
    return restore_tree(
        archive_path, root, stamp, TRAINING_DIR_MODE, TRAINING_FILE_MODE, create_root=True
    )


def restore_tree(
    archive_path: Path,
    root: Path,
    stamp: str,
    dir_mode: int,
    file_mode: int,
    *,
    create_root: bool = False,
) -> dict[str, Any]:
    """Extracts a checked archive into ROOT; whatever was there is moved aside, never deleted."""
    report = inspect_archive(archive_path)
    if not report["safe"]:
        raise SystemExit(f"archivo no seguro: {report['problems']}")
    if not stamp.replace("-", "").isalnum():
        raise SystemExit("sello invalido")
    if create_root:
        root.mkdir(mode=dir_mode, parents=True, exist_ok=True)
    existing = [p for p in root.iterdir() if not p.name.startswith(".replaced-")]
    moved = 0
    if existing:
        aside = root / f".replaced-{stamp}"
        aside.mkdir(mode=dir_mode)  # falla si ya existe: nunca mezcla dos restauraciones
        for entry in existing:
            os.replace(entry, aside / entry.name)
            moved += 1
    skipped = 0
    with tarfile.open(archive_path, "r:gz") as tar:
        for member in tar:
            try:
                tar.extract(member, root, filter="data")
            except tarfile.FilterError:
                skipped += 1  # e.g. a symlink pointing outside: M1 never follows them anyway
    for current, dirs, files in os.walk(root, followlinks=False):
        here = Path(current)
        if here == root:
            dirs[:] = [d for d in dirs if not d.startswith(".replaced-")]  # set aside as-is
        else:
            os.chmod(here, dir_mode)
        for name in files:
            target = here / name
            if not target.is_symlink():
                os.chmod(target, file_mode)
    return {**report, "moved_aside": moved, "skipped": skipped}


def main(argv: list[str]) -> int:
    if len(argv) >= 3 and argv[0] == "snapshot":
        immutable = "--immutable" in argv[3:]
        report = snapshot(Path(argv[1]), Path(argv[2]), source_immutable=immutable)
        print(json.dumps(report, sort_keys=True))
        return 0
    if len(argv) >= 2 and argv[0] == "inspect":
        report = inspect(Path(argv[1]), immutable="--immutable" in argv[2:])
        print(json.dumps(report, sort_keys=True))
        return 0 if report["integrity"] == "ok" and report["foreign_key_errors"] == 0 else 1
    if len(argv) == 3 and argv[0] == "status-write":
        status_write(Path(argv[1]), argv[2])
        return 0
    if len(argv) == 2 and argv[0] == "remove":
        target = Path(argv[1])
        # Only the temporary copies this helper is asked to create; never the live database.
        if not target.name.startswith(".nexaro-backup-") or not target.name.endswith(".db"):
            raise SystemExit(f"se niega a borrar {target}")
        target.unlink(missing_ok=True)
        return 0
    if len(argv) in (3, 4) and argv[0] == "archive" and argv[3:] in ([], ["--optional"]):
        source = Path(argv[1])
        if argv[3:] and not source.is_dir():
            print(json.dumps({"present": False}, sort_keys=True))
            return 0
        print(json.dumps({"present": True, **archive(source, Path(argv[2]))}, sort_keys=True))
        return 0
    if len(argv) == 2 and argv[0] == "inspect-archive":
        report = inspect_archive(Path(argv[1]))
        print(json.dumps(report, sort_keys=True))
        return 0 if report["safe"] else 1
    if len(argv) == 4 and argv[0] == "restore-workspaces":
        report = restore_workspaces(Path(argv[1]), Path(argv[2]), argv[3])
        print(json.dumps(report, sort_keys=True))
        return 0
    if len(argv) == 4 and argv[0] == "restore-training":
        report = restore_training(Path(argv[1]), Path(argv[2]), argv[3])
        print(json.dumps(report, sort_keys=True))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
