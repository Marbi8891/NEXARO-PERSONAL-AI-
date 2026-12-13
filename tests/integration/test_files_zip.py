"""Importación ZIP al almacenamiento común: límites, jerarquía, anidación y permisos."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from nexaro_core.config import Settings
from tests.conftest import HEADERS, ORIGIN

Factory = Callable[..., TestClient]


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        MAX_BODY_BYTES=200,
        FILE_MAX_BYTES=1000,
        FILE_QUOTA_BYTES=2500,
    )


def make_zip(entries: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return output.getvalue()


def import_zip(client: TestClient, data: bytes):
    return client.post(
        "/api/files/import-zip",
        content=data,
        headers={**HEADERS, "Content-Type": "application/zip"},
    )


def test_imports_supported_files_and_preserves_folder_context(logged_in: Factory) -> None:
    user = logged_in("zip@example.com")
    nested = make_zip({"subcarpeta/resumen.md": b"# Resumen\nMaterial de estudio."})
    archive = make_zip(
        {
            "OPOSICIONES/BLOQUE I/Tema 1.pdf": b"%PDF-1.7\n",
            "OPOSICIONES/BLOQUE II/Notas.md": b"# Notas\nLey 39/2015.",
            "OPOSICIONES/Interno.zip": nested,
            "__MACOSX/._Notas.md": b"recurso",
            "../fuera.txt": b"no debe guardarse",
            "ignorar.exe": b"MZ",
        }
    )

    response = import_zip(user, archive)

    assert response.status_code == 201, response.text
    result = response.json()
    assert result["imported"] == 3
    assert result["skipped"] >= 3
    names = {item["name"] for item in result["files"]}
    assert "OPOSICIONES — BLOQUE I — Tema 1.pdf" in names
    assert "OPOSICIONES — BLOQUE II — Notas.md" in names
    assert "OPOSICIONES — subcarpeta — resumen.md" in names
    listed = user.get("/api/files").json()["files"]
    assert len(listed) == 3


def test_rejects_non_zip_and_invalid_zip_without_partial_writes(logged_in: Factory) -> None:
    user = logged_in("invalid-zip@example.com")
    assert import_zip(user, b"not a zip").status_code == 422
    assert user.get("/api/files").json()["files"] == []


def test_zip_import_does_not_raise_global_body_limit_for_other_routes(
    logged_in: Factory,
) -> None:
    user = logged_in("limits-zip@example.com")
    # Bytes pseudoaleatorios para que el ZIP supere 200 B sin superar 1.000 B por archivo.
    content = bytes(32 + ((index * 73 + 19) % 90) for index in range(700))
    archive = make_zip({"nota.md": content})
    imported = import_zip(user, archive)
    assert imported.status_code == 201, imported.text
    # El límite global por defecto sigue aplicándose a rutas distintas de archivos.
    response = user.post(
        "/api/projects",
        json={"name": "x" * (3 * 1024 * 1024)},
        headers=HEADERS,
    )
    assert response.status_code == 413


def test_zip_import_requires_session_and_same_origin(
    client: TestClient, logged_in: Factory
) -> None:
    archive = make_zip({"nota.md": b"# Nota"})
    assert (
        client.post(
            "/api/files/import-zip",
            content=archive,
            headers={**HEADERS, "Content-Type": "application/zip"},
        ).status_code
        == 401
    )
    user = logged_in("origin-zip@example.com")
    denied = user.post(
        "/api/files/import-zip",
        content=archive,
        headers={"Origin": "https://evil.example", "Content-Type": "application/zip"},
    )
    assert denied.status_code == 403
