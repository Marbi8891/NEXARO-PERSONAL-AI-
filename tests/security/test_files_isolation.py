"""Aislamiento del almacenamiento común de archivos (ADR-0030).

Un archivo solo existe para su propietario: otro usuario recibe 404 en todas las rutas (también al
intentar copiarlo a Conocimiento) y el archivo sigue intacto. El contenido compartido por SHA-256
no se filtra entre usuarios, y un archivo no puede ir a un proyecto ajeno (API ni base).
"""

import sqlite3
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.database import Database
from tests.conftest import HEADERS

pytestmark = pytest.mark.security
Factory = Callable[..., TestClient]
CSV = b"ciudad,ventas\nMadrid,10\n"


def upload(client: TestClient, data: bytes = CSV, name: str = "ventas.csv", **params: str):
    return client.post(
        "/api/files",
        params={"name": name, **params},
        content=data,
        headers={**HEADERS, "Content-Type": "text/csv"},
    )


def test_files_of_another_user_do_not_exist(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com")
    file_id = upload(owner).json()["id"]
    outsider = logged_in("outsider@example.com", role="admin")
    item = f"/api/files/{file_id}"

    assert outsider.get(item).status_code == 404
    assert outsider.get(f"{item}/content").status_code == 404
    assert outsider.patch(item, json={"name": "robado.csv"}, headers=HEADERS).status_code == 404
    assert outsider.delete(item, headers=HEADERS).status_code == 404
    org = outsider.post(
        "/api/organizations", json={"name": "Ajena", "slug": "ajena"}, headers=HEADERS
    ).json()["id"]
    copied = outsider.post(
        f"/api/organizations/{org}/documents/from-file/{file_id}", headers=HEADERS
    )
    assert copied.status_code == 404, "ni con permiso en su organización copia un archivo ajeno"
    assert outsider.get("/api/files").json()["files"] == []

    assert owner.get(f"{item}/content").content == CSV
    assert owner.get(item).json()["name"] == "ventas.csv"


def test_shared_content_never_leaks_between_users(logged_in: Factory, database: Database) -> None:
    first = logged_in("first@example.com")
    second = logged_in("second@example.com")
    mine = upload(first).json()
    theirs = upload(second, name="otra.csv").json()
    assert mine["sha256"] == theirs["sha256"]
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM file_blobs").fetchone()["n"] == 1

    assert first.delete(f"/api/files/{mine['id']}", headers=HEADERS).status_code == 204
    assert second.get(f"/api/files/{theirs['id']}/content").content == CSV, "sigue para el otro"
    assert second.delete(f"/api/files/{theirs['id']}", headers=HEADERS).status_code == 204
    with database.connect() as db:
        assert db.execute("SELECT COUNT(*) AS n FROM file_blobs").fetchone()["n"] == 0


def test_files_cannot_go_into_another_users_project(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com")
    project = owner.post("/api/projects", json={"name": "Privado"}, headers=HEADERS).json()["id"]
    outsider = logged_in("outsider@example.com")
    assert upload(outsider, project_id=project).status_code == 404
    own = upload(outsider).json()["id"]
    moved = outsider.patch(f"/api/files/{own}", json={"project_id": project}, headers=HEADERS)
    assert moved.status_code == 404

    with database.connect() as db, pytest.raises(sqlite3.IntegrityError, match="mismo propietario"):
        db.execute("UPDATE files SET project_id = ? WHERE id = ?", (project, own))
