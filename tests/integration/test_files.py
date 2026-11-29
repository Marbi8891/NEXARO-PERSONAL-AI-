"""Almacenamiento común de archivos (ADR-0030): subida, tipos, límites, proyectos, descarga y
paso a Conocimiento con el servicio de documentos existente."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from nexaro_core.database import Database
from tests.conftest import HEADERS, ORIGIN, audit_actions

Factory = Callable[..., TestClient]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Límites pequeños para probarlos: el global (200 B) es menor que el de archivos (1000 B)."""
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        MAX_BODY_BYTES=200,
        FILE_MAX_BYTES=1000,
        FILE_QUOTA_BYTES=2500,
    )


def upload(
    client: TestClient, data: bytes, name: str, content_type: str = "", **params: str
) -> Any:
    headers = {**HEADERS, "Content-Type": content_type} if content_type else dict(HEADERS)
    return client.post("/api/files", params={"name": name, **params}, content=data, headers=headers)


def test_upload_list_download_rename_and_delete(logged_in: Factory, database: Database) -> None:
    user = logged_in("user@example.com")
    data = b"region;importe\n" + b"Norte;1.234,50\n" * 30  # 465 B: más que el límite global
    created = upload(user, data, "../../ventas.csv", "text/csv", source="datalab")
    assert created.status_code == 201, created.text
    file = created.json()
    assert (file["name"], file["kind"], file["mime_type"], file["size_bytes"], file["source"]) == (
        "ventas.csv",
        "data",
        "text/csv",
        len(data),
        "datalab",
    ), "sin carpetas en el nombre"

    listed = user.get("/api/files").json()
    assert [f["id"] for f in listed["files"]] == [file["id"]]
    assert listed["usage"] == {
        "files": 1,
        "used_bytes": len(data),
        "quota_bytes": 2500,
        "max_file_bytes": 1000,
        "max_files": 1000,
    }
    assert user.get("/api/files?kind=document").json()["files"] == []

    content = user.get(f"/api/files/{file['id']}/content")
    assert content.content == data
    assert content.headers["content-disposition"] == "attachment; filename*=UTF-8''ventas.csv"
    assert content.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in content.headers["content-security-policy"]

    renamed = user.patch(f"/api/files/{file['id']}", json={"name": "q1.csv"}, headers=HEADERS)
    assert renamed.json()["name"] == "q1.csv"
    assert user.delete(f"/api/files/{file['id']}", headers=HEADERS).status_code == 204
    assert user.get(f"/api/files/{file['id']}").status_code == 404
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM file_blobs").fetchone()["n"] == 0
        dump = " ".join(str(tuple(r)) for r in db.execute("SELECT * FROM audit_events"))
    assert {"file.upload", "file.delete"} <= set(audit_actions(database))
    assert "ventas.csv" not in dump and "q1.csv" not in dump, "la auditoría no guarda nombres"


@pytest.mark.parametrize(
    ("data", "name", "content_type", "status"),
    [
        (b"%PDF-1.7\n", "informe.pdf", "application/pdf", 201),
        (b"# Notas\n", "notas.md", "application/octet-stream", 201),  # tipo por extensión
        (b'{"a": 1}', "datos.json", "", 201),
        (b"MZ\x90\x00", "programa.exe", "application/octet-stream", 415),
        (b"<html></html>", "pagina.html", "text/html", 415),
        (b"hola", "falso.pdf", "application/pdf", 422),
        (b"a,b\x00c", "binario.csv", "text/csv", 422),
        (b"\xff\xfe\xfa", "latin.csv", "text/csv", 422),
        (b"", "vacio.txt", "text/plain", 422),
        (b"x" * 1001, "grande.txt", "text/plain", 413),
    ],
)
def test_only_supported_and_valid_content_is_stored(
    logged_in: Factory, data: bytes, name: str, content_type: str, status: int
) -> None:
    user = logged_in("user@example.com")
    assert upload(user, data, name, content_type).status_code == status


def test_quota_and_the_global_body_limit_still_applies_elsewhere(logged_in: Factory) -> None:
    user = logged_in("user@example.com")
    for index in range(2):
        assert upload(user, b"x" * 900, f"{index}.txt", "text/plain").status_code == 201
    over = upload(user, b"y" * 900, "2.txt", "text/plain")
    assert over.status_code == 413
    assert "espacio" in over.json()["detail"]
    other = user.post("/api/projects", json={"name": "x" * 300}, headers=HEADERS)
    assert other.status_code == 413, "solo la subida de archivos amplía el límite de cuerpo"


def test_files_belong_to_own_projects(logged_in: Factory) -> None:
    user = logged_in("user@example.com")
    project = user.post("/api/projects", json={"name": "Taller"}, headers=HEADERS).json()["id"]
    inside = upload(user, b"a\n1\n", "a.csv", "text/csv", project_id=project).json()
    upload(user, b"b\n2\n", "b.csv", "text/csv")
    assert [f["name"] for f in user.get(f"/api/files?project_id={project}").json()["files"]] == [
        "a.csv"
    ]
    out = user.patch(f"/api/files/{inside['id']}", json={"project_id": None}, headers=HEADERS)
    assert out.json()["project_id"] is None
    assert user.delete(f"/api/projects/{project}", headers=HEADERS).status_code == 204


def test_requires_session_and_same_origin(client: TestClient, logged_in: Factory) -> None:
    assert client.get("/api/files").status_code == 401
    user = logged_in("user@example.com")
    refused = user.post(
        "/api/files",
        params={"name": "a.txt"},
        content=b"hola",
        headers={"Origin": "https://evil.example", "Content-Type": "text/plain"},
    )
    assert refused.status_code == 403


def test_a_file_becomes_knowledge_with_document_permissions(
    logged_in: Factory, add_user: Callable[..., str], database: Database
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = owner.post(
        "/api/organizations", json={"name": "Acme", "slug": "acme"}, headers=HEADERS
    ).json()["id"]
    file = upload(owner, b"Las copias se cifran con AES-256.", "politica.txt", "text/plain").json()
    created = owner.post(
        f"/api/organizations/{org}/documents/from-file/{file['id']}", headers=HEADERS
    )
    assert created.status_code == 201, created.text
    hits = owner.get(f"/api/organizations/{org}/documents/search?q=cifran").json()["results"]
    assert hits and "AES-256" in hits[0]["snippet"]
    with database.connect() as db:
        row = db.execute("SELECT title, source, file_id FROM documents").fetchone()
    assert tuple(row) == ("politica", "politica.txt", file["id"])

    # El documento es una copia: borrar el archivo no lo borra, solo suelta el vínculo.
    assert owner.delete(f"/api/files/{file['id']}", headers=HEADERS).status_code == 204
    with database.connect() as db:
        assert db.execute("SELECT file_id FROM documents").fetchone()["file_id"] is None
    assert owner.get(f"/api/organizations/{org}/documents/search?q=cifran").json()["results"]

    viewer = logged_in("viewer@example.com")
    owner.post(
        f"/api/organizations/{org}/members",
        json={"email": "viewer@example.com", "role": "viewer"},
        headers=HEADERS,
    )
    mine = upload(viewer, b"nota del lector", "nota.txt", "text/plain").json()["id"]
    denied = viewer.post(f"/api/organizations/{org}/documents/from-file/{mine}", headers=HEADERS)
    assert denied.status_code == 403, "un lector no escribe en Conocimiento"
