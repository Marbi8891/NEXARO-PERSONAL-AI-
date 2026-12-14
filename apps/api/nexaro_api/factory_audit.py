"""Fábrica F1, modo AUDIT: composición de la descarga, el workspace, el ejecutor y el motor de
ejecuciones (ADR-EAP-004). Vive en la capa de aplicación porque usa `factory` y `agent_runtime`
(los productos no se importan entre sí).

Una auditoría es una ejecución del motor (M4) con pasos fijos:

1. `factory.fetch`: el backend fija la referencia a un commit (API de GitHub), descarga el tarball
   de ese commit (`codeload.github.com`) y lo extrae con `safe_members` en `src/` de un workspace
   propio de la auditoría. Solo esos dos hosts y sin seguir redirecciones.
2. `factory.analyze` (uno por analizador): el ejecutor, sin red, ejecuta el analizador sobre `src/`
   y los hallazgos se normalizan y se guardan (`replace_findings`, que se puede reintentar).
3. `factory.finish`: se vuelve a resumir el árbol. Si cambió, la auditoría falla
   (`workspace_modified`). Después se borra el workspace.

La lanza una persona con `agents:run` en la organización. Es un flujo fijo, sin un modelo que
elija herramientas, así que no pasa por las concesiones de M6: lo autoriza la API al crearlo.
"""

from __future__ import annotations

import asyncio
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from nexaro_core.config import Settings
from nexaro_core.database import Database, begin_write
from products.agent_runtime import engine, executor_client
from products.agent_runtime.contracts import ExecutionLimits
from products.agent_runtime.engine import ClaimedStep, StepOutcome, StepSpec
from products.agent_runtime.runner import Handler, StepFailedError
from products.agent_runtime.workspaces import (
    Limits,
    Workspace,
    WorkspaceError,
    ensure_root,
    workspace_for_project,
    workspace_key,
)
from products.factory import audit

AGENT = "factory-auditor"
FETCH, ANALYZE, FINISH = "factory.fetch", "factory.analyze", "factory.finish"
MAX_DOWNLOAD = 60 * 1024 * 1024
ANALYZER_TIMEOUT = 120
ANALYZER_OUTPUT = 256 * 1024
ALLOWED_EXIT_CODES = (0, 1)  # Bandit devuelve 1 cuando encuentra algo
_LIMITS = Limits(
    max_file_bytes=audit.MAX_FILE_BYTES,
    quota_bytes=audit.MAX_TOTAL_BYTES,
    max_entries=audit.MAX_FILES * 2,
)

Fetcher = Callable[[str, str, str], tuple[str, bytes]]  # (dueño, repo, ref) → (sha, tar.gz)
Runner = Callable[[str, list[str]], bytes]  # (clave del workspace, argv) → stdout


# --- descarga desde GitHub -------------------------------------------------------------------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        raise urllib.error.HTTPError(args[1].full_url, 400, "redirect", args[3], None)


_OPENER = urllib.request.build_opener(_NoRedirect)


def _get(url: str, accept: str, limit: int) -> bytes:
    # Solo dos hosts fijos y rutas construidas con valores ya validados (sin SSRF).
    if not url.startswith(("https://api.github.com/", "https://codeload.github.com/")):
        raise ValueError("host no permitido")
    request = urllib.request.Request(  # noqa: S310 - esquema y host comprobados arriba
        url, headers={"Accept": accept, "User-Agent": "nexaro-factory-audit"}
    )
    with _OPENER.open(request, timeout=30) as response:  # nosec B310
        data: bytes = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("descarga demasiado grande")
    return data


def github_fetch(owner: str, name: str, ref: str) -> tuple[str, bytes]:
    sha = _get(
        f"https://api.github.com/repos/{owner}/{name}/commits/{ref}",
        "application/vnd.github.sha",
        100,
    ).decode("ascii", "replace")
    sha = audit.check_sha(sha)
    archive = _get(
        f"https://codeload.github.com/{owner}/{name}/tar.gz/{sha}", "application/gzip", MAX_DOWNLOAD
    )
    return sha, archive


def executor_runner(settings: Settings) -> Runner:
    def run(key: str, argv: list[str]) -> bytes:
        result = executor_client.run(
            settings.agent_executor_socket,
            workspace_key=key,
            argv=argv,
            timeout_seconds=ANALYZER_TIMEOUT,
            max_output_bytes=ANALYZER_OUTPUT,
        )
        if result.timed_out:
            raise StepFailedError("analyzer_timeout", not_applied=True)
        if result.truncated:
            raise StepFailedError("analyzer_output_truncated", not_applied=True)
        if result.exit_code not in ALLOWED_EXIT_CODES:
            raise StepFailedError("analyzer_failed", not_applied=True)
        return result.stdout

    return run


# --- servicio --------------------------------------------------------------------------------


def _project(audit_id: str) -> str:
    return f"factory-audit:{audit_id}"


def _read_tree(ws: Workspace, base: str = audit.SOURCE_DIR) -> list[tuple[str, bytes]]:
    """Todos los ficheros bajo `src/`. Un enlace u otro tipo de entrada cambia el resumen."""
    files: list[tuple[str, bytes]] = []
    stack = [base]
    while stack:
        current = stack.pop()
        for entry in ws.list_dir(current):
            path = f"{current}/{entry.name}"
            if entry.kind == "dir":
                stack.append(path)
            elif entry.kind == "file":
                files.append((path.removeprefix(f"{base}/"), ws.read_file(path)))
            else:
                files.append((path.removeprefix(f"{base}/"), b"\0nexaro:not-a-regular-file"))
    return files


@dataclass
class AuditService:
    database: Database
    workspace_root: Path
    fetch: Fetcher
    run: Runner

    def _paths(self, organization_id: str, audit_id: str) -> tuple[Path, str]:
        root = ensure_root(self.workspace_root)
        path = workspace_for_project(root, organization_id, _project(audit_id))
        return path, workspace_key(organization_id, _project(audit_id))

    def _audit(self, step: ClaimedStep) -> Any:
        audit_id = (step.input or {}).get("audit_id")
        with self.database.connect() as db:
            row = audit.audit_row(db, str(audit_id))
            repo = audit.get_repository(db, row["organization_id"], row["repository_id"])
        if row["organization_id"] != step.organization_id:
            raise StepFailedError("audit_mismatch", not_applied=True)
        return row, repo

    def do_fetch(self, step: ClaimedStep) -> dict[str, Any]:
        row, repo = self._audit(step)
        try:
            sha, archive = self.fetch(repo["owner"], repo["name"], row["ref"])
        except (urllib.error.URLError, OSError, ValueError):
            raise StepFailedError("fetch_failed", not_applied=True) from None
        try:
            extracted = audit.safe_members(archive)
        except Exception:  # tarball corrupto o no gzip
            raise StepFailedError("bad_archive", not_applied=True) from None
        path, _ = self._paths(row["organization_id"], row["id"])
        shutil.rmtree(path / audit.SOURCE_DIR, ignore_errors=True)  # reintento: árbol limpio
        ws = Workspace(path, _LIMITS)
        written: list[tuple[str, bytes]] = []
        skipped = extracted.skipped
        for relative, data in extracted.files:
            try:
                ws.write_file(f"{audit.SOURCE_DIR}/{relative}", data)
                written.append((relative, data))
            except WorkspaceError:  # ruta demasiado larga o profunda, cuota...
                skipped += 1
        with self.database.connect() as db:
            begin_write(db)
            audit.set_fetched(db, row["id"], sha, audit.tree_digest(written), len(written), skipped)
        return {"commit": sha, "files": len(written), "skipped": skipped}

    def do_analyze(self, step: ClaimedStep) -> dict[str, Any]:
        row, _ = self._audit(step)
        name = str((step.input or {}).get("analyzer"))
        if name not in audit.ANALYZERS:
            raise StepFailedError("unknown_analyzer", not_applied=True)
        _, key = self._paths(row["organization_id"], row["id"])
        try:
            stdout = self.run(key, list(audit.ANALYZERS[name].argv))
        except executor_client.ExecutorError:
            raise StepFailedError("executor_unavailable", not_applied=True) from None
        try:
            findings = audit.parse_output(name, stdout)
        except audit.AuditError:
            raise StepFailedError("analyzer_bad_output", not_applied=True) from None
        with self.database.connect() as db:
            begin_write(db)
            audit.replace_findings(db, row["id"], audit.ANALYZERS[name].name, findings)
        return {"analyzer": name, "findings": len(findings)}

    def do_finish(self, step: ClaimedStep) -> dict[str, Any]:
        row, _ = self._audit(step)
        path, _ = self._paths(row["organization_id"], row["id"])
        files = _read_tree(Workspace(path, _LIMITS))
        with self.database.connect() as db:
            begin_write(db)
            status = audit.finish(db, row["id"], audit.tree_digest(files))
        shutil.rmtree(path, ignore_errors=True)
        return {"status": status}

    def handlers(self) -> dict[str, Handler]:
        def wrap(fn: Callable[[ClaimedStep], dict[str, Any]]) -> Handler:
            async def handle(step: ClaimedStep) -> StepOutcome:
                return StepOutcome(output=await asyncio.to_thread(fn, step))

            return handle

        return {
            FETCH: wrap(self.do_fetch),
            ANALYZE: wrap(self.do_analyze),
            FINISH: wrap(self.do_finish),
        }


def start(
    database: Database, organization_id: str, repo_id: str, ref: str, user_id: str
) -> dict[str, Any]:
    """Crea la auditoría y su ejecución con los pasos fijos, en una transacción."""
    with database.connect() as db:
        begin_write(db)
        audit_id = audit.create_audit(db, organization_id, repo_id, ref, user_id)
        repo = audit.get_repository(db, organization_id, repo_id)
        args = {"audit_id": audit_id}
        steps = [
            StepSpec(FETCH, side_effects=True, idempotent=True, max_attempts=2, input=args),
            *(
                StepSpec(ANALYZE, False, True, max_attempts=2, input={**args, "analyzer": name})
                for name in audit.ANALYZERS
            ),
            StepSpec(FINISH, side_effects=True, idempotent=True, max_attempts=2, input=args),
        ]
        run, _ = engine.create_run(
            db,
            organization_id=organization_id,
            goal=f"AUDIT {repo['owner']}/{repo['name']}@{ref}",
            limits=ExecutionLimits(max_steps=10, max_seconds=1800),
            autonomy_level=2,
            triggered_by=user_id,
            builtin_agent=AGENT,
            steps=steps,
        )
        db.execute("UPDATE factory_audits SET run_id = ? WHERE id = ?", (run["id"], audit_id))
        return audit.get_audit(db, organization_id, audit_id)
