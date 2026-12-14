"""Fábrica F1, modo AUDIT: extracción segura, hallazgos solo de herramientas, reproducibilidad,
solo lectura, idempotencia, motor de ejecuciones y API con aislamiento entre organizaciones.

Los analizadores son los reales (Ruff, Bandit, detect-secrets). Aquí se ejecutan con un proceso
local en el workspace en lugar del servicio ejecutor, que necesita Docker: lo que se prueba es el
flujo, el parseo y las garantías, no el sandbox (que tiene sus propios tests)."""

import asyncio
import io
import subprocess
import sys
import tarfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api import factory_audit
from nexaro_api.bootstrap import migrate
from nexaro_core.database import Database, begin_write
from nexaro_core.identity import create_user
from products.agent_runtime import engine
from products.agent_runtime.runner import Runner
from products.factory import audit
from tests.conftest import HEADERS, PASSWORD
from tests.integration.test_org_agents import add, create_org

SHA = "a" * 40
# Secretos de prueba montados en tiempo de ejecución: el fuente no contiene el patrón (el
# gitleaks del CI lo marcaría), el tarball de la prueba sí.
FAKE_AWS = "AKIA" + "IOSFODNN7EXAMPLE"
PEM = "-----BEGIN RSA " + "PRIVATE KEY-----"
APP = (
    "import pickle\n"
    "import subprocess\n\n"
    f'AWS_KEY = "{FAKE_AWS}"\n\n\n'
    "def run(cmd):\n"
    "    subprocess.call(cmd, shell=True)\n"
    "    return pickle.loads(cmd)\n\n\n"
    "print(undefined_name)\n"
).encode()
KEY = f"{PEM}\nMIIEowIBAAKCAQEA0x\n{PEM.replace('BEGIN', 'END')}\n".encode()
Factory = Callable[..., TestClient]


def tarball(extra: bool = True) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:

        def add_file(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))

        add_file("repo-abc/pkg/app.py", APP)
        add_file("repo-abc/keys/id_rsa.pem", KEY)
        add_file("repo-abc/pkg/clean.py", b"def ok():\n    return 1\n")
        if extra:
            link = tarfile.TarInfo("repo-abc/link")
            link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
            tar.addfile(link)
            add_file("repo-abc/../evil.py", b"x = 1\n")
            add_file("/abs.py", b"x = 1\n")
            add_file("repo-abc/big.bin", b"0" * (audit.MAX_FILE_BYTES + 1))
    return buffer.getvalue()


def local_runner(root: Path) -> factory_audit.Runner:
    """Como el ejecutor: cwd = workspace, argv tal cual (con el intérprete de los tests)."""

    def run(key: str, argv: list[str]) -> bytes:
        result = subprocess.run(  # noqa: S603
            [sys.executable, *argv[1:]],
            cwd=root / key,
            capture_output=True,
            timeout=120,
            check=False,
        )
        assert result.returncode in (0, 1), result.stderr
        return result.stdout

    return run


@pytest.fixture
def store(tmp_path: Path) -> Database:
    db = Database(tmp_path / "factory.db")
    db.ensure_parent()
    migrate(db)
    return db


def org_and_repo(db: Any) -> tuple[str, str, str]:
    user = create_user(db, f"{uuid.uuid4().hex[:8]}@example.com", PASSWORD, approved=True)
    org = str(uuid.uuid4())
    db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, 'Acme', ?)", (org, org))
    repo = audit.create_repository(db, org, user, "https://github.com/acme/demo")
    return org, user, repo["id"]


def drive(store: Database, service: factory_audit.AuditService, ticks: int = 8) -> None:
    runner = Runner(store, service.handlers(), lease_seconds=300)
    for _ in range(ticks):
        asyncio.run(runner.tick())


def audited(
    store: Database, tmp_path: Path, archive: bytes, runner: Any = None
) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    with store.connect() as db:
        begin_write(db)
        org, user, repo = org_and_repo(db)
    item = factory_audit.start(store, org, repo, "main", user)
    root = tmp_path / "ws"
    service = factory_audit.AuditService(
        store, root, lambda *_: (SHA, archive), runner or local_runner(root)
    )
    drive(store, service)
    with store.connect() as db:
        result = audit.get_audit(db, org, item["id"])
        findings = audit.list_findings(db, org, item["id"], limit=500)
    return org, result, findings


def test_safe_extraction_skips_dangerous_members() -> None:
    extracted = audit.safe_members(tarball())
    assert [p for p, _ in extracted.files] == ["keys/id_rsa.pem", "pkg/app.py", "pkg/clean.py"]
    assert extracted.skipped == 4  # enlace, `..`, ruta absoluta y fichero demasiado grande


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "https://gitlab.com/a/b",
        "https://github.com.evil.com/a/b",
        "git@github.com:a/b.git",
        "https://github.com/a",
        "https://github.com/a/..",
        "https://github.com/-a/b",
    ],
)
def test_only_public_github_urls(url: str) -> None:
    with pytest.raises(audit.AuditError):
        audit.parse_repo_url(url)
    assert audit.parse_repo_url("https://github.com/Marbi8891/NEXARO-PERSONAL-AI-.git") == (
        "Marbi8891",
        "NEXARO-PERSONAL-AI-",
    )


def test_fetch_only_talks_to_github() -> None:
    with pytest.raises(ValueError, match="host"):
        factory_audit._get("https://evil.example/x", "*/*", 10)


def test_audit_finds_every_seeded_issue_from_tools_only(store: Database, tmp_path: Path) -> None:
    _, result, findings = audited(store, tmp_path, tarball())
    assert result["status"] == "completed" and result["commit_sha"] == SHA
    assert (result["file_count"], result["skipped_count"]) == (3, 4)
    found = {(f["tool"], f["rule"], f["path"]) for f in findings}
    assert ("bandit", "B602", "pkg/app.py") in found  # shell=True
    assert ("bandit", "B301", "pkg/app.py") in found  # pickle
    assert ("ruff", "F821", "pkg/app.py") in found  # nombre no definido
    assert ("detect-secrets", "AWS Access Key", "pkg/app.py") in found
    assert ("detect-secrets", "Private Key", "keys/id_rsa.pem") in found
    assert {f["tool"] for f in findings} <= {"ruff", "bandit", "detect-secrets"}
    assert not any(f["path"] == "pkg/clean.py" for f in findings)
    assert result["counts"]["critical"] == 1
    # Ningún valor secreto en los hallazgos.
    assert not any(FAKE_AWS in f["message"] or PEM in f["message"] for f in findings)
    assert not (tmp_path / "ws").exists() or not any((tmp_path / "ws").iterdir())


def test_same_commit_gives_the_same_fingerprints(store: Database, tmp_path: Path) -> None:
    _, _, first = audited(store, tmp_path / "1", tarball())
    _, _, second = audited(store, tmp_path / "2", tarball())
    assert {f["fingerprint"] for f in first} == {f["fingerprint"] for f in second}


def test_an_analyzer_that_writes_to_the_tree_fails_the_audit(
    store: Database, tmp_path: Path
) -> None:
    root = tmp_path / "ws"
    honest = local_runner(root)

    def tampering(key: str, argv: list[str]) -> bytes:
        (root / key / audit.SOURCE_DIR / "pkg" / "planted.py").write_text("x = 1\n")
        return honest(key, argv)

    _, result, _ = audited(store, tmp_path, tarball(extra=False), tampering)
    assert (result["status"], result["error_kind"]) == ("failed", "workspace_modified")


def test_findings_are_replaced_on_retry_not_duplicated(store: Database) -> None:
    with store.connect() as db:
        begin_write(db)
        org, user, repo = org_and_repo(db)
        audit_id = audit.create_audit(db, org, repo, "main", user)
        finding = audit.Finding("bandit", "B602", "high", "a.py", 3, "shell")
        audit.replace_findings(db, audit_id, "bandit", [finding])
        audit.replace_findings(db, audit_id, "bandit", [finding])
        assert audit.get_audit(db, org, audit_id)["total"] == 1


def test_unparseable_output_is_an_error_not_a_clean_audit() -> None:
    with pytest.raises(audit.AuditError):
        audit.parse_output("bandit", b"no es json")


def test_fetch_failure_fails_the_run(store: Database, tmp_path: Path) -> None:
    def broken(*_: Any) -> tuple[str, bytes]:
        raise OSError("sin red")

    with store.connect() as db:
        begin_write(db)
        org, user, repo = org_and_repo(db)
    item = factory_audit.start(store, org, repo, "main", user)
    service = factory_audit.AuditService(store, tmp_path / "ws", broken, local_runner(tmp_path))
    drive(store, service)
    with store.connect() as db:
        run = engine.get_run(db, org, item["run_id"])
    assert (run["status"], run["error_kind"]) == ("failed", "fetch_failed")


def test_api_roles_isolation_and_report(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org, beta = create_org(owner), create_org(owner, "beta")
    base = f"/api/organizations/{org}/factory"
    bad = owner.post(
        f"{base}/repositories", json={"url": "https://gitlab.com/a/b"}, headers=HEADERS
    )
    assert bad.status_code == 422
    repo = owner.post(
        f"{base}/repositories", json={"url": "https://github.com/acme/demo"}, headers=HEADERS
    )
    assert repo.status_code == 201
    repo_id = repo.json()["id"]
    started = owner.post(f"{base}/repositories/{repo_id}/audits", json={}, headers=HEADERS)
    assert started.status_code == 201, started.text
    audit_id, run_id = started.json()["id"], started.json()["run_id"]
    assert started.json()["status"] == "pending" and started.json()["ref"] == "HEAD"

    viewer = logged_in("viewer@example.com")
    add(owner, org, "viewer@example.com", "viewer")
    assert viewer.get(f"{base}/audits/{audit_id}").status_code == 200
    started_by_viewer = viewer.post(
        f"{base}/repositories/{repo_id}/audits", json={}, headers=HEADERS
    )
    assert started_by_viewer.status_code == 403

    other = f"/api/organizations/{beta}/factory"
    for path in (
        f"/audits/{audit_id}",
        f"/audits/{audit_id}/findings",
        f"/audits/{audit_id}/report.md",
        f"/repositories/{repo_id}/audits",
    ):
        assert owner.get(other + path).status_code == 404
    assert (
        owner.post(f"{other}/repositories/{repo_id}/audits", json={}, headers=HEADERS).status_code
        == 404
    )
    outsider = logged_in("outsider@example.com")
    assert outsider.get(f"{base}/repositories").status_code == 404

    report = owner.get(f"{base}/audits/{audit_id}/report.md")
    assert report.status_code == 200 and "# Auditoría de acme/demo" in report.text
    # Si la ejecución se cancela, la auditoría figura como fallida.
    owner.post(f"/api/organizations/{org}/runs/{run_id}/cancel", headers=HEADERS)
    shown = owner.get(f"{base}/audits/{audit_id}").json()
    assert (shown["status"], shown["error_kind"]) == ("failed", "cancelled_by_user")
