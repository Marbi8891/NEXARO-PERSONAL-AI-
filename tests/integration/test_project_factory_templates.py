"""Project Factory: catálogo versionado, preview e instanciación segura."""
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import HEADERS

BASE = "/api/factory/templates"


def test_catalog_is_versioned_and_exposes_a_preview(client: TestClient) -> None:
    response = client.get(BASE)
    assert response.status_code == 200
    entries = response.json()["templates"]
    assert {item["id"] for item in entries} >= {"python-library", "python-cli", "web-static"}
    assert all(item["version"] == "1.0.0" for item in entries)


def test_template_preview_and_instantiation_create_a_workspace(
    logged_in: Any, database: Any
) -> None:
    ana = logged_in("template-owner@example.com")
    catalogue = ana.get(BASE)
    assert catalogue.status_code == 200
    entries = catalogue.json()["templates"]
    python = next(item for item in entries if item["id"] == "python-library")
    assert python["version"] == "1.0.0"

    preview = ana.get(f"{BASE}/python-library/1.0.0")
    assert preview.status_code == 200
    assert preview.json()["checksum"] == python["checksum"]
    assert "src/{{package_name}}/__init__.py" in {
        item["path"] for item in preview.json()["files"]
    }

    created = ana.post(
        f"{BASE}/python-library/1.0.0/instantiate",
        json={"name": "Mi Biblioteca"},
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    result = created.json()
    workspace_id = result["workspace"]["id"]
    assert result["template"]["checksum"] == python["checksum"]
    assert "src/mi_biblioteca/__init__.py" in result["files"]

    listing = ana.get(f"/api/workspaces/{workspace_id}/files")
    assert listing.status_code == 200
    paths = {item["path"] for item in listing.json()["files"]}
    assert {"README.md", "src", "tests", ".gitignore"} <= paths

    source = ana.get(
        f"/api/workspaces/{workspace_id}/files/content",
        params={"path": "src/mi_biblioteca/__init__.py"},
    )
    assert source.status_code == 200
    assert "def greet(name: str)" in source.json()["content"]

    with database.connect() as db:
        row = db.execute(
            "SELECT template_id, template_version, template_checksum "
            "FROM factory_template_instantiations WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()
    assert row is not None
    assert tuple(row) == ("python-library", "1.0.0", python["checksum"])


def test_unknown_template_version_and_unsafe_names_are_rejected(logged_in: Any) -> None:
    ana = logged_in("template-validation@example.com")
    missing = ana.get(f"{BASE}/python-library/9.9.9")
    assert missing.status_code == 404
    unsafe = ana.post(
        f"{BASE}/python-library/1.0.0/instantiate",
        json={"name": "<script>alert(1)</script>"},
        headers=HEADERS,
    )
    assert unsafe.status_code == 422


def test_template_catalog_contains_no_executable_hooks() -> None:
    from products.factory.template_catalog import TEMPLATES

    for template in TEMPLATES:
        assert all(not item.path.startswith(("scripts/", ".github/")) for item in template.files)
        assert all("postinstall" not in item.content.lower() for item in template.files)
