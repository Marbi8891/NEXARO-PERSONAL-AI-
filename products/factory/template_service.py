"""Instanciación segura de plantillas declarativas de Project Factory."""
from __future__ import annotations

import keyword
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from pathlib import Path
from typing import Any

from products.factory import patch_engine
from products.factory.template_catalog import ProjectTemplate, get_template

MAX_TEMPLATE_FILES = 50
MAX_TEMPLATE_BYTES = 1_000_000


class TemplateError(ValueError):
    pass


def _package_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_")[:40]
    if not slug:
        slug = "new_project"
    if not slug[0].isalpha():
        slug = f"project_{slug}"
    if keyword.iskeyword(slug):
        slug = f"{slug}_project"
    return slug


def _render_files(template: ProjectTemplate, project_name: str) -> list[dict[str, str]]:
    clean_name = " ".join(project_name.split())
    if not clean_name or len(clean_name) > 120 or any(
        not (char.isalnum() or char in " .-_") for char in clean_name
    ):
        raise TemplateError(
            "El nombre del proyecto solo admite letras, números, espacios, punto y guion"
        )
    project_name = clean_name
    package_name = _package_name(project_name)
    rendered: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    total = 0
    if not 1 <= len(template.files) <= MAX_TEMPLATE_FILES:
        raise TemplateError("La plantilla contiene demasiados archivos")
    for item in template.files:
        path = item.path.replace("{{package_name}}", package_name)
        path = path.replace("{{project_name}}", project_name)
        content = item.content.replace("{{project_name}}", project_name)
        content = content.replace("{{package_name}}", package_name)
        try:
            path = patch_engine._safe_relative_path(path)
        except patch_engine.PatchError as error:
            raise TemplateError(f"Ruta de plantilla no permitida: {item.path}") from error
        if path.casefold() in seen_paths:
            raise TemplateError(f"La plantilla repite la ruta {path}")
        seen_paths.add(path.casefold())
        encoded = content.encode("utf-8")
        total += len(encoded)
        if len(encoded) > patch_engine.MAX_FILE_BYTES or total > MAX_TEMPLATE_BYTES:
            raise TemplateError("La plantilla supera el límite de tamaño")
        rendered.append({"path": path, "content": content})
    return rendered


def instantiate_template(
    db: sqlite3.Connection,
    user_id: str,
    root: Path,
    *,
    template_id: str,
    version: str,
    name: str,
    project_id: str | None = None,
) -> dict[str, Any]:
    try:
        template = get_template(template_id, version)
    except KeyError:
        raise TemplateError("Plantilla o versión no encontrada") from None
    rendered = _render_files(template, name)
    workspace = patch_engine.create_workspace(
        db, user_id, root, name, project_id=project_id
    )
    workspace_path = root / workspace["relative_path"]
    try:
        for item in rendered:
            relative = patch_engine._safe_relative_path(item["path"])
            target = patch_engine._file_path(workspace_path, relative, allow_missing=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=".nexaro-template-", delete=False
            ) as tmp:
                tmp.write(item["content"].encode("utf-8"))
                tmp.flush()
                os.fsync(tmp.fileno())
                temporary = Path(tmp.name)
            os.chmod(temporary, 0o644)
            os.replace(temporary, target)
        db.execute(
            """INSERT INTO factory_template_instantiations
               (id, workspace_id, owner_user_id, template_id, template_version, template_checksum)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                str(uuid.uuid4()),
                workspace["id"],
                user_id,
                template.template_id,
                template.version,
                template.checksum,
            ),
        )
    except Exception:
        shutil.rmtree(workspace_path, ignore_errors=True)
        raise
    return {
        "workspace": workspace,
        "template": template.public(),
        "files": [item["path"] for item in rendered],
    }
