"""Modo AUDIT de la Fábrica, fase F1 (ADR-EAP-004, docs/enterprise/SOFTWARE_FACTORY.md).

Auditoría de solo lectura de un repositorio público de GitHub fijado a un commit. Este módulo es
la parte pura y de datos; la descarga, el workspace, el ejecutor y el motor se componen en
`nexaro_api.factory_audit` (los productos no se importan entre sí).

Reglas que protegen los tests:

- **Los hallazgos los producen herramientas, no modelos.** Cada hallazgo sale de la salida JSON
  de Ruff, Bandit o detect-secrets ejecutados en el sandbox sin red; aquí solo se normalizan.
- **Reproducible:** mismo commit → mismas huellas. La huella no depende del orden ni de la hora.
- **Solo lectura:** el árbol se resume antes y después (`tree_digest`); si cambia, la auditoría
  falla. Los analizadores se lanzan sin caché ni configuración del repositorio (`--isolated`).
- **Extracción segura del tarball:** sin enlaces, dispositivos, rutas absolutas ni `..`; con
  límites de ficheros y de bytes. Lo que no cumple se omite y se cuenta.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tarfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

SEVERITIES = ("critical", "high", "medium", "low", "informational")
SOURCE_DIR = "src"  # el código va en src/ dentro del workspace de la auditoría
MAX_FILES = 5000
MAX_FILE_BYTES = 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_FINDINGS_PER_TOOL = 2000
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_URL = re.compile(r"^https://github\.com/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


class AuditError(ValueError):
    """Petición no válida (mensaje apto para el usuario)."""


class AuditNotFoundError(LookupError):
    pass


# --- repositorio y referencia ----------------------------------------------------------------


def parse_repo_url(url: str) -> tuple[str, str]:
    """Solo `https://github.com/<propietario>/<repo>`: nada de otros hosts (sin SSRF)."""
    match = _URL.match(url.strip())
    if (
        not match
        or not _OWNER.match(match[1])
        or not _NAME.match(match[2])
        or match[2]
        in (
            ".",
            "..",
        )
    ):
        raise AuditError("Solo se admiten repositorios públicos https://github.com/<dueño>/<repo>")
    return match[1], match[2]


def check_ref(ref: str) -> str:
    if not _REF.match(ref) or ".." in ref or ref.startswith("/") or ref.endswith("/"):
        raise AuditError("Referencia no válida")
    return ref


def check_sha(sha: str) -> str:
    sha = sha.strip().lower()
    if not _SHA.match(sha):
        raise AuditError("GitHub no devolvió un commit válido")
    return sha


# --- extracción segura -----------------------------------------------------------------------


@dataclass(frozen=True)
class Extracted:
    files: list[tuple[str, bytes]]
    skipped: int


def safe_members(archive: bytes) -> Extracted:
    """Ficheros regulares del tarball de GitHub (`<repo>-<sha>/...`), sin el primer directorio.
    Se omite todo lo demás: enlaces, dispositivos, rutas absolutas o con `..`, ficheros grandes y
    lo que exceda los límites."""
    files: list[tuple[str, bytes]] = []
    skipped = total = 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar:
            if not member.isfile():
                skipped += 0 if member.isdir() else 1
                continue
            parts = member.name.split("/")[1:]  # fuera el directorio raíz del tarball
            if (
                not parts
                or member.name.startswith("/")
                or any(p in ("", ".", "..") or "\x00" in p or "\\" in p for p in parts)
                or member.size > MAX_FILE_BYTES
                or len(files) >= MAX_FILES
                or total + member.size > MAX_TOTAL_BYTES
            ):
                skipped += 1
                continue
            source = tar.extractfile(member)
            if source is None:
                skipped += 1
                continue
            data = source.read(MAX_FILE_BYTES + 1)
            if len(data) != member.size:
                skipped += 1
                continue
            files.append(("/".join(parts), data))
            total += member.size
    return Extracted(sorted(files), skipped)


def tree_digest(files: list[tuple[str, bytes]]) -> str:
    """Resumen del árbol: rutas ordenadas y el SHA-256 de cada contenido."""
    digest = hashlib.sha256()
    for path, data in sorted(files):
        digest.update(path.encode() + b"\0" + hashlib.sha256(data).digest())
    return digest.hexdigest()


# --- analizadores ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    tool: str
    rule: str
    severity: str
    path: str
    line: int
    message: str

    @property
    def fingerprint(self) -> str:
        raw = "\0".join((self.tool, self.rule, self.path, str(self.line), self.message))
        return hashlib.sha256(raw.encode()).hexdigest()


def _rel(path: str) -> str:
    path = path.replace("\\", "/")
    marker = f"{SOURCE_DIR}/"
    return path.split(marker, 1)[1] if marker in path else path.lstrip("./")


def _ruff(stdout: bytes) -> list[Finding]:
    items = []
    for r in json.loads(stdout or b"[]"):
        code = str(r.get("code") or "syntax")
        severity = "medium" if code.startswith("E9") or code == "syntax" else "low"
        items.append(
            Finding(
                "ruff",
                code,
                severity,
                _rel(r["filename"]),
                int(r["location"]["row"]),
                str(r["message"])[:500],
            )
        )
    return items


_BANDIT = {"HIGH": "high", "MEDIUM": "medium", "LOW": "low"}


def _bandit(stdout: bytes) -> list[Finding]:
    return [
        Finding(
            "bandit",
            str(r["test_id"]),
            _BANDIT.get(str(r["issue_severity"]), "informational"),
            _rel(r["filename"]),
            int(r["line_number"]),
            str(r["issue_text"])[:500],
        )
        for r in json.loads(stdout or b"{}").get("results", [])
    ]


def _secrets(stdout: bytes) -> list[Finding]:
    """Sin el valor del secreto: solo su tipo y su posición."""
    found = []
    for path, items in json.loads(stdout or b"{}").get("results", {}).items():
        for item in items:
            kind = str(item["type"])
            severity = "critical" if "Private Key" in kind else "high"
            found.append(
                Finding(
                    "detect-secrets",
                    kind,
                    severity,
                    _rel(path),
                    int(item["line_number"]),
                    f"Posible secreto: {kind}",
                )
            )
    return found


@dataclass(frozen=True)
class Analyzer:
    name: str
    argv: tuple[str, ...]
    parse: Callable[[bytes], list[Finding]]


# Sin configuración del repositorio ni caché (no se escribe nada en el árbol). Ruff sin las reglas
# S: las de seguridad son de Bandit, para no duplicar hallazgos.
ANALYZERS: dict[str, Analyzer] = {
    a.name: a
    for a in (
        Analyzer(
            "ruff",
            (
                "python3",
                "-m",
                "ruff",
                "check",
                "--output-format",
                "json",
                "--no-cache",
                "--isolated",
                "--select",
                "E9,F,B",
                "--exit-zero",
                SOURCE_DIR,
            ),
            _ruff,
        ),
        Analyzer(
            "bandit", ("python3", "-m", "bandit", "-r", "-f", "json", "-q", SOURCE_DIR), _bandit
        ),
        Analyzer(
            "secrets",
            ("python3", "-m", "detect_secrets", "scan", "--all-files", SOURCE_DIR),
            _secrets,
        ),
    )
}


def parse_output(analyzer: str, stdout: bytes) -> list[Finding]:
    """Salida del analizador → hallazgos únicos y ordenados. Una salida que no se entiende es un
    error del paso, no una auditoría limpia."""
    try:
        findings = ANALYZERS[analyzer].parse(stdout)
    except (ValueError, KeyError, TypeError) as error:
        raise AuditError(f"Salida de {analyzer} no válida") from error
    unique = {f.fingerprint: f for f in findings}
    if len(unique) > MAX_FINDINGS_PER_TOOL:
        raise AuditError(f"{analyzer}: más de {MAX_FINDINGS_PER_TOOL} hallazgos")
    return sorted(unique.values(), key=lambda f: (f.path, f.line, f.rule))


# --- almacenamiento --------------------------------------------------------------------------


def create_repository(
    db: sqlite3.Connection, organization_id: str, user_id: str, url: str
) -> dict[str, Any]:
    owner, name = parse_repo_url(url)
    existing = db.execute(
        "SELECT id FROM factory_repositories WHERE organization_id = ? AND provider = 'github'"
        " AND owner = ? AND name = ?",
        (organization_id, owner, name),
    ).fetchone()
    if existing is not None:
        return get_repository(db, organization_id, existing["id"])
    repo_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO factory_repositories (id, organization_id, provider, owner, name, created_by)"
        " VALUES (?, ?, 'github', ?, ?, ?)",
        (repo_id, organization_id, owner, name, user_id),
    )
    return get_repository(db, organization_id, repo_id)


def get_repository(db: sqlite3.Connection, organization_id: str, repo_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT id, provider, owner, name, created_by, created_at FROM factory_repositories"
        " WHERE id = ? AND organization_id = ?",
        (repo_id, organization_id),
    ).fetchone()
    if row is None:
        raise AuditNotFoundError(repo_id)
    return {**dict(row), "url": f"https://github.com/{row['owner']}/{row['name']}"}


def list_repositories(db: sqlite3.Connection, organization_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT id FROM factory_repositories WHERE organization_id = ? ORDER BY owner, name",
        (organization_id,),
    ).fetchall()
    return [get_repository(db, organization_id, r["id"]) for r in rows]


def create_audit(
    db: sqlite3.Connection, organization_id: str, repo_id: str, ref: str, user_id: str
) -> str:
    get_repository(db, organization_id, repo_id)
    audit_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO factory_audits (id, organization_id, repository_id, ref, status, created_by)"
        " VALUES (?, ?, ?, ?, 'pending', ?)",
        (audit_id, organization_id, repo_id, check_ref(ref), user_id),
    )
    return audit_id


def audit_row(db: sqlite3.Connection, audit_id: str) -> sqlite3.Row:
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM factory_audits WHERE id = ?", (audit_id,)
    ).fetchone()
    if row is None:
        raise AuditNotFoundError(audit_id)
    return row


def set_fetched(
    db: sqlite3.Connection, audit_id: str, commit_sha: str, digest: str, files: int, skipped: int
) -> None:
    db.execute(
        "UPDATE factory_audits SET status = 'running', commit_sha = ?, tree_digest = ?,"
        " file_count = ?, skipped_count = ? WHERE id = ?",
        (check_sha(commit_sha), digest, files, skipped, audit_id),
    )


def replace_findings(
    db: sqlite3.Connection, audit_id: str, tool: str, findings: list[Finding]
) -> None:
    """Idempotente: reintentar un análisis sustituye sus hallazgos, no los duplica."""
    row = audit_row(db, audit_id)
    db.execute("DELETE FROM factory_findings WHERE audit_id = ? AND tool = ?", (audit_id, tool))
    db.executemany(
        "INSERT INTO factory_findings (id, organization_id, audit_id, tool, rule, severity, path,"
        " line, message, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                str(uuid.uuid4()),
                row["organization_id"],
                audit_id,
                f.tool,
                f.rule,
                f.severity,
                f.path,
                f.line,
                f.message,
                f.fingerprint,
            )
            for f in findings
        ],
    )


def finish(db: sqlite3.Connection, audit_id: str, digest_after: str) -> str:
    row = audit_row(db, audit_id)
    status = "completed" if digest_after == row["tree_digest"] else "failed"
    db.execute(
        "UPDATE factory_audits SET status = ?, error_kind = ?, finished_at = CURRENT_TIMESTAMP"
        " WHERE id = ?",
        (status, None if status == "completed" else "workspace_modified", audit_id),
    )
    return status


def fail(db: sqlite3.Connection, audit_id: str, error_kind: str) -> None:
    db.execute(
        "UPDATE factory_audits SET status = 'failed', error_kind = ?,"
        " finished_at = CURRENT_TIMESTAMP WHERE id = ? AND status IN ('pending', 'running')",
        (error_kind[:64], audit_id),
    )


def get_audit(db: sqlite3.Connection, organization_id: str, audit_id: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT a.*, r.owner, r.name FROM factory_audits a"
        " JOIN factory_repositories r ON r.id = a.repository_id"
        " WHERE a.id = ? AND a.organization_id = ?",
        (audit_id, organization_id),
    ).fetchone()
    if row is None:
        raise AuditNotFoundError(audit_id)
    counts = dict.fromkeys(SEVERITIES, 0)
    for r in db.execute(
        "SELECT severity, COUNT(*) AS n FROM factory_findings WHERE audit_id = ? GROUP BY severity",
        (audit_id,),
    ):
        counts[r["severity"]] = r["n"]
    return {**dict(row), "counts": counts, "total": sum(counts.values())}


def list_audits(db: sqlite3.Connection, organization_id: str, repo_id: str) -> list[dict[str, Any]]:
    get_repository(db, organization_id, repo_id)
    rows = db.execute(
        "SELECT id FROM factory_audits WHERE repository_id = ? AND organization_id = ?"
        " ORDER BY created_at DESC, id LIMIT 50",
        (repo_id, organization_id),
    ).fetchall()
    return [get_audit(db, organization_id, r["id"]) for r in rows]


def list_findings(
    db: sqlite3.Connection,
    organization_id: str,
    audit_id: str,
    *,
    severity: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    get_audit(db, organization_id, audit_id)
    order = "CASE severity " + " ".join(f"WHEN '{s}' THEN {i}" for i, s in enumerate(SEVERITIES))
    sql = (
        "SELECT tool, rule, severity, path, line, message, fingerprint FROM factory_findings"
        " WHERE audit_id = ?"
    )
    params: list[Any] = [audit_id]
    if severity is not None:
        sql += " AND severity = ?"
        params.append(severity)
    sql += f" ORDER BY {order} END, path, line, rule LIMIT ? OFFSET ?"  # nosec B608 - constantes
    params += [max(1, min(limit, 500)), max(0, offset)]
    return [dict(r) for r in db.execute(sql, params)]


def report_markdown(db: sqlite3.Connection, organization_id: str, audit_id: str) -> str:
    """Informe determinista: mismo commit y mismos hallazgos → mismo texto."""
    audit = get_audit(db, organization_id, audit_id)
    findings = list_findings(db, organization_id, audit_id, limit=500)
    lines = [
        f"# Auditoría de {audit['owner']}/{audit['name']}",
        "",
        f"- Commit: `{audit['commit_sha'] or 'pendiente'}` (referencia `{audit['ref']}`)",
        f"- Estado: {audit['status']}"
        + (f" ({audit['error_kind']})" if audit["error_kind"] else ""),
        f"- Ficheros analizados: {audit['file_count'] or 0};"
        f" omitidos: {audit['skipped_count'] or 0}",
        "- Herramientas: Ruff (E9, F, B), Bandit y detect-secrets, sin red y sin configuración del"
        " repositorio.",
        "",
        "| Severidad | Hallazgos |",
        "|---|---|",
        *(f"| {s} | {audit['counts'][s]} |" for s in SEVERITIES),
        "",
    ]
    if findings:
        lines += [
            "| Severidad | Herramienta | Regla | Ubicación | Descripción |",
            "|---|---|---|---|---|",
        ]
        for f in findings:
            message = f["message"].replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {f['severity']} | {f['tool']} | {f['rule']} | `{f['path']}:{f['line']}` |"
                f" {message} |"
            )
        if audit["total"] > len(findings):
            lines.append(f"\nSe muestran {len(findings)} de {audit['total']}; el resto, en la API.")
    else:
        lines.append("Sin hallazgos de estas herramientas. No es una garantía de seguridad.")
    return "\n".join(lines) + "\n"
