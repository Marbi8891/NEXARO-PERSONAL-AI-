"""Ejecución backend con allowlist y journal persistente.

No acepta comandos shell ni herramientas declaradas por el modelo. El caller selecciona una
operación tipada; el backend resuelve el ejecutor. Los repositorios y archivos son datos no
confiables y nunca pueden ampliar esta allowlist.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 48_000
MAX_FILE_BYTES = 256 * 1024
COMMAND_TIMEOUT_SECONDS = 300

SENSITIVE_PARTS = frozenset(
    {".aws", ".azure", ".docker", ".git", ".gnupg", ".kube", ".ssh", ".terraform"}
)
SENSITIVE_NAMES = frozenset(
    {
        ".env",
        ".git-credentials",
        ".netrc",
        ".npmrc",
        ".pypirc",
        "credentials.json",
        "secrets.json",
        "service-account.json",
        "service_account.json",
        "token.json",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "terraform.tfstate",
    }
)
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".tfstate", ".kdbx", ".jks", ".keystore")
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret|authorization)"
    r"(\s*[:=]\s*)([\"']?)([^\s,;\"']+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)


class OperationStatus(str, Enum):
    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    VERIFIED = "VERIFIED"


@dataclass(frozen=True)
class ToolRequest:
    tool: str
    action: str
    path: str | None = None
    approved: bool = False

    def parameters(self) -> dict[str, Any]:
        return {"action": self.action, "path": self.path, "approved": self.approved}


@dataclass(frozen=True)
class ToolResult:
    status: OperationStatus
    output: str
    exit_code: int | None
    evidence: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class Operation:
    id: str
    owner_user_id: str
    tool: str
    parameters: dict[str, Any]
    status: OperationStatus
    exit_code: int | None
    result: dict[str, Any]
    evidence: list[dict[str, Any]]
    created_at: str
    started_at: str | None
    finished_at: str | None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def init_schema(db: sqlite3.Connection) -> None:
    """Esquema equivalente a la migración versionada, usado por pruebas unitarias."""
    db.execute(
        """CREATE TABLE agent_operations (
            id TEXT PRIMARY KEY,
            owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            tool TEXT NOT NULL,
            parameters_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN
                ('PLANNED','RUNNING','SUCCEEDED','FAILED','BLOCKED','VERIFIED')),
            exit_code INTEGER,
            result_json TEXT NOT NULL DEFAULT '{}',
            evidence_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT
        )"""
    )
    db.execute(
        "CREATE INDEX idx_agent_operations_owner_created "
        "ON agent_operations(owner_user_id, created_at DESC)"
    )
    db.execute(
        "CREATE UNIQUE INDEX idx_agent_operations_one_running_per_owner "
        "ON agent_operations(owner_user_id) WHERE status='RUNNING'"
    )


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _redact_output(value: str) -> str:
    value = _PRIVATE_KEY.sub("[PRIVATE KEY REDACTED]", value)
    value = _BEARER.sub("Bearer [REDACTED]", value)
    value = _SECRET_ASSIGNMENT.sub(r"\1\2[REDACTED]", value)
    return value[:MAX_OUTPUT_CHARS]


def _row(row: sqlite3.Row) -> Operation:
    return Operation(
        id=row["id"],
        owner_user_id=row["owner_user_id"],
        tool=row["tool"],
        parameters=json.loads(row["parameters_json"]),
        status=OperationStatus(row["status"]),
        exit_code=row["exit_code"],
        result=json.loads(row["result_json"]),
        evidence=json.loads(row["evidence_json"]),
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


def get_operation(
    db: sqlite3.Connection, owner_user_id: str, operation_id: str
) -> Operation | None:
    row = db.execute(
        "SELECT * FROM agent_operations WHERE id=? AND owner_user_id=?",
        (operation_id, owner_user_id),
    ).fetchone()
    return _row(row) if row else None


def _relative_parts(relative: str | None) -> tuple[str, ...]:
    if relative is None or "\\" in relative or ":" in relative or "\x00" in relative:
        raise ValueError("Ruta relativa no válida")
    if relative in ("", "."):
        return ()
    parts = relative.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("La ruta debe ser relativa y no puede contener traversal")
    if any(
        part.casefold() in SENSITIVE_PARTS
        or part.casefold() in SENSITIVE_NAMES
        or part.casefold().startswith(".env")
        or "credentials" in part.casefold()
        or "secret" in part.casefold()
        or part.casefold().endswith(SENSITIVE_SUFFIXES)
        for part in parts
    ):
        raise ValueError("La ruta apunta a un almacén de secretos o archivo sensible")
    return tuple(parts)


def _open_directory(root: Path, parts: tuple[str, ...]) -> int:
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    directory = getattr(os, "O_DIRECTORY", 0)
    if not nofollow or not directory:
        raise OSError("El sistema no ofrece apertura segura de directorios; operación bloqueada")
    fd = os.open(root, os.O_RDONLY | directory | nofollow)
    try:
        for part in parts:
            child = os.open(part, os.O_RDONLY | directory | nofollow, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


class ToolExecutionEngine:
    """Ejecutores concretos y cerrados. No existe una API para pasar argv arbitrario."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve(strict=True)
        if not self.workspace_root.is_dir():
            raise ValueError("El workspace debe ser un directorio")
        if self.workspace_root == Path(self.workspace_root.anchor) or self.workspace_root == Path.home():
            raise ValueError("El workspace no puede ser la raíz del sistema ni el directorio personal")

    def _filesystem(self, request: ToolRequest) -> ToolResult:
        parts = _relative_parts(request.path)
        if request.action == "list":
            fd = _open_directory(self.workspace_root, parts)
            try:
                entries = sorted(os.listdir(fd))[:200]
            finally:
                os.close(fd)
            return ToolResult(
                OperationStatus.SUCCEEDED,
                "\n".join(entries),
                0,
                ({"kind": "directory_listing", "path": request.path, "entries": len(entries)},),
            )
        if request.action == "read":
            if not parts:
                raise ValueError("Indica un archivo dentro del workspace")
            parent_fd = _open_directory(self.workspace_root, parts[:-1])
            try:
                nofollow = getattr(os, "O_NOFOLLOW", 0)
                if not nofollow:
                    raise OSError("El sistema no ofrece O_NOFOLLOW; lectura bloqueada")
                file_fd = os.open(parts[-1], os.O_RDONLY | nofollow, dir_fd=parent_fd)
                try:
                    metadata = os.fstat(file_fd)
                    if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_FILE_BYTES:
                        raise ValueError("El archivo no es regular o supera el límite")
                    chunks: list[bytes] = []
                    remaining = MAX_FILE_BYTES + 1
                    while remaining:
                        chunk = os.read(file_fd, min(65536, remaining))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        remaining -= len(chunk)
                    raw = b"".join(chunks)
                    if len(raw) > MAX_FILE_BYTES:
                        raise ValueError("El archivo supera el límite")
                    content = raw.decode("utf-8")
                finally:
                    os.close(file_fd)
            finally:
                os.close(parent_fd)
            return ToolResult(
                OperationStatus.SUCCEEDED,
                _redact_output(content),
                0,
                ({"kind": "file_read", "path": request.path, "bytes": len(raw)},),
            )
        raise ValueError("Acción filesystem no permitida")

    def _command(self, argv: list[str], action: str) -> ToolResult:
        completed = subprocess.run(
            argv,
            cwd=self.workspace_root,
            shell=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=COMMAND_TIMEOUT_SECONDS,
            env={
                "PATH": os.environ.get("PATH", ""),
                "LANG": "C.UTF-8",
                "PYTHONIOENCODING": "utf-8",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": os.devnull,
                "GIT_OPTIONAL_LOCKS": "0",
                "GIT_TERMINAL_PROMPT": "0",
                "GIT_PAGER": "cat",
                "PAGER": "cat",
            },
            check=False,
        )
        output = _redact_output(completed.stdout + completed.stderr)
        evidence = (
            {
                "kind": "process",
                "argv": argv,
                "cwd": str(self.workspace_root),
                "exit_code": completed.returncode,
            },
        )
        return ToolResult(
            OperationStatus.SUCCEEDED if completed.returncode == 0 else OperationStatus.FAILED,
            output,
            completed.returncode,
            evidence,
        )

    def execute(self, request: ToolRequest) -> ToolResult:
        try:
            if request.tool == "filesystem":
                return self._filesystem(request)
            if request.tool == "git" and request.action == "status":
                return self._command(
                    [
                        "git",
                        "-c",
                        "core.fsmonitor=false",
                        "--no-pager",
                        "status",
                        "--short",
                        "--branch",
                    ],
                    request.action,
                )
            if request.tool == "git" and request.action == "diff":
                return self._command(
                    [
                        "git",
                        "-c",
                        "core.fsmonitor=false",
                        "--no-pager",
                        "diff",
                        "--no-ext-diff",
                        "--no-textconv",
                        "--",
                    ],
                    request.action,
                )
            if request.tool == "testing" and request.action == "pytest":
                if not request.approved:
                    reason = "La ejecución de pruebas requiere aprobación explícita."
                    evidence = {"kind": "approval_required", "action": "pytest"}
                else:
                    reason = (
                        "pytest está bloqueado hasta disponer de un sandbox aislado del backend."
                    )
                    evidence = {"kind": "sandbox_not_configured", "action": "pytest"}
                return ToolResult(
                    OperationStatus.BLOCKED,
                    reason,
                    None,
                    (evidence,),
                )
            if request.tool == "testing" and request.action == "ruff":
                return self._command([sys.executable, "-m", "ruff", "check", "."], request.action)
            # GitHub, Docker, escritura de archivos y terminal genérica no se simulan.
            return ToolResult(
                OperationStatus.BLOCKED,
                "Herramienta o acción no habilitada en este runtime.",
                None,
                ({"kind": "tool_not_configured", "tool": request.tool, "action": request.action},),
            )
        except subprocess.TimeoutExpired as exc:
            output = _redact_output(str(exc.stdout or "") + str(exc.stderr or ""))
            return ToolResult(
                OperationStatus.FAILED,
                output or "Tiempo de ejecución agotado.",
                None,
                ({"kind": "timeout", "seconds": COMMAND_TIMEOUT_SECONDS},),
            )
        except (OSError, UnicodeError, ValueError) as exc:
            return ToolResult(
                OperationStatus.FAILED,
                str(exc)[:2000],
                None,
                ({"kind": "execution_error", "error_type": type(exc).__name__},),
            )


def execute_and_record(
    db: sqlite3.Connection,
    owner_user_id: str,
    request: ToolRequest,
    engine: ToolExecutionEngine,
) -> Operation:
    """Registra antes de ejecutar; el éxito solo se verifica con salida y evidencia reales."""
    operation_id = str(uuid.uuid4())
    created = utc_now()
    db.execute(
        "INSERT INTO agent_operations(id,owner_user_id,tool,parameters_json,status,created_at) "
        "VALUES(?,?,?,?,?,?)",
        (
            operation_id,
            owner_user_id,
            request.tool,
            _json(request.parameters()),
            OperationStatus.PLANNED.value,
            created,
        ),
    )
    db.commit()  # PLANNED sobrevive a una caída antes de iniciar el ejecutor.
    started = utc_now()
    try:
        db.execute(
            "UPDATE agent_operations SET status=?, started_at=? WHERE id=? AND status=?",
            (OperationStatus.RUNNING.value, started, operation_id, OperationStatus.PLANNED.value),
        )
        db.commit()  # RUNNING queda durable mientras la herramienta está trabajando.
    except sqlite3.IntegrityError:
        db.rollback()
        db.execute(
            "UPDATE agent_operations SET status=?, result_json=?, evidence_json=?, finished_at=? "
            "WHERE id=? AND status=?",
            (
                OperationStatus.BLOCKED.value,
                _json({"output": "Ya hay una operación activa para este usuario."}),
                _json([{"kind": "concurrency_limit"}]),
                utc_now(),
                operation_id,
                OperationStatus.PLANNED.value,
            ),
        )
        db.commit()
        row = db.execute(
            "SELECT * FROM agent_operations WHERE id=?", (operation_id,)
        ).fetchone()
        if row is None:
            raise RuntimeError("No se pudo recuperar la operación bloqueada")
        return _row(row)
    try:
        result = engine.execute(request)
    except Exception as exc:
        result = ToolResult(
            OperationStatus.FAILED,
            "El ejecutor produjo un error interno; consulta el registro del servidor.",
            None,
            ({"kind": "unexpected_executor_error", "error_type": type(exc).__name__},),
        )
    finished = utc_now()
    status = result.status
    if status == OperationStatus.SUCCEEDED:
        db.execute(
            "UPDATE agent_operations SET status=?, exit_code=?, result_json=?, evidence_json=? "
            "WHERE id=? AND status=?",
            (
                OperationStatus.SUCCEEDED.value,
                result.exit_code,
                _json({"output": result.output, "content_trust": "untrusted"}),
                _json(list(result.evidence)),
                operation_id,
                OperationStatus.RUNNING.value,
            ),
        )
        db.commit()
        # No output text alone can verify an operation: require exit code and structured evidence.
        status = (
            OperationStatus.VERIFIED
            if result.exit_code == 0 and result.evidence
            else OperationStatus.FAILED
        )
    db.execute(
        "UPDATE agent_operations SET status=?, exit_code=?, result_json=?, evidence_json=?, "
        "finished_at=? WHERE id=? AND status IN (?,?)",
        (
            status.value,
            result.exit_code,
            _json({"output": result.output, "content_trust": "untrusted"}),
            _json(list(result.evidence)),
            finished,
            operation_id,
            OperationStatus.RUNNING.value,
            OperationStatus.SUCCEEDED.value,
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM agent_operations WHERE id=?", (operation_id,)).fetchone()
    if row is None:
        raise RuntimeError("No se pudo recuperar la operación registrada")
    return _row(row)


def operation_public(operation: Operation) -> dict[str, Any]:
    return {
        "operation_id": operation.id,
        "tool": operation.tool,
        "parameters": operation.parameters,
        "status": operation.status.value,
        "exit_code": operation.exit_code,
        "result": operation.result,
        "evidence": operation.evidence,
        "created_at": operation.created_at,
        "started_at": operation.started_at,
        "finished_at": operation.finished_at,
    }


def recover_interrupted_operations(db: sqlite3.Connection) -> int:
    """Marca como FAILED las operaciones que seguían PLANNED/RUNNING tras reiniciar."""
    cursor = db.execute(
        "UPDATE agent_operations SET status=?, result_json=?, evidence_json=?, finished_at=? "
        "WHERE status IN (?,?)",
        (
            OperationStatus.FAILED.value,
            _json(
                {
                    "output": (
                        "Ejecución interrumpida por el reinicio del backend; requiere revisión."
                    ),
                    "content_trust": "untrusted",
                }
            ),
            _json([{"kind": "interrupted_on_restart"}]),
            utc_now(),
            OperationStatus.PLANNED.value,
            OperationStatus.RUNNING.value,
        ),
    )
    return cursor.rowcount
