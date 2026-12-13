"""Prompt Packs: manifiestos portables, catálogo oficial e instalaciones por organización.

Los packs guardan snapshots validados de prompts. No ejecutan modelos ni workflows.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, cast

from products.personal_ai import prompt_library as prompts

OFFICIAL_PACKS_PATH = Path(__file__).parent / "catalogue" / "packs.json"
PACK_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,79}$")
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
MAX_PACKS_PROMPTS = 100
MAX_MANIFEST_BYTES = 1_000_000


class PromptPackError(ValueError):
    """Manifiesto o pack no válido."""


class PromptPackConflict(PromptPackError):
    """El pack o una instalación con esa versión ya existe."""


def _official_definitions() -> list[dict[str, Any]]:
    raw = json.loads(OFFICIAL_PACKS_PATH.read_text(encoding="utf-8"))
    packs = raw.get("packs")
    if (
        raw.get("schema_version") != "1.0"
        or not isinstance(packs, list)
        or any(not isinstance(pack, dict) for pack in packs)
    ):
        raise PromptPackError("Catálogo oficial de packs no válido")
    return cast(list[dict[str, Any]], packs)


def official_packs() -> list[dict[str, Any]]:
    result = []
    for item in _official_definitions():
        result.append(
            {
                "id": item["id"],
                "name": item["name"],
                "description": item["description"],
                "version": item["version"],
                "category": item["category"],
                "prompt_count": len(item["catalogue_ids"]),
                "source": "official",
            }
        )
    return result


def official_manifest(pack_id: str) -> dict[str, Any] | None:
    definition = next((p for p in _official_definitions() if p["id"] == pack_id), None)
    if definition is None:
        return None
    entries = []
    for catalogue_id in definition["catalogue_ids"]:
        entry = prompts.catalogue_entry(catalogue_id)
        if entry is None:
            raise PromptPackError(
                f"El pack oficial referencia un prompt inexistente: {catalogue_id}"
            )
        clean = prompts.validate(entry)
        entries.append({"source_id": catalogue_id, **clean})
    return {
        "schema_version": "1.0",
        "pack": {
            "id": definition["id"],
            "name": definition["name"],
            "description": definition["description"],
            "version": definition["version"],
            "author": "NEXARO",
        },
        "prompts": entries,
    }


def validate_manifest(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != {"schema_version", "pack", "prompts"}:
        raise PromptPackError("El manifiesto debe contener schema_version, pack y prompts")
    try:
        encoded = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PromptPackError("El manifiesto no es JSON válido") from exc
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise PromptPackError("El manifiesto supera 1 MB")
    if raw["schema_version"] != "1.0":
        raise PromptPackError("Versión de esquema no compatible")
    pack = raw["pack"]
    if not isinstance(pack, dict) or set(pack) - {"id", "name", "description", "version", "author"}:
        raise PromptPackError("Metadatos del pack no válidos")
    pack_id = str(pack.get("id", ""))
    version = str(pack.get("version", ""))
    name = " ".join(str(pack.get("name", "")).split())
    description = str(pack.get("description", "")).strip()
    author = " ".join(str(pack.get("author", "")).split())
    if not PACK_ID.fullmatch(pack_id) or pack_id == "official":
        raise PromptPackError("Identificador de pack no válido o reservado")
    if not SEMVER.fullmatch(version) or len(version) > 40:
        raise PromptPackError("La versión del pack debe seguir SemVer y no superar 40 caracteres")
    if not 2 <= len(name) <= 120 or len(description) > 1000 or len(author) > 120:
        raise PromptPackError("Nombre, descripción o autor fuera de límites")
    raw_prompts = raw["prompts"]
    if not isinstance(raw_prompts, list) or not 1 <= len(raw_prompts) <= MAX_PACKS_PROMPTS:
        raise PromptPackError(f"El pack debe contener entre 1 y {MAX_PACKS_PROMPTS} prompts")
    clean_prompts = []
    source_ids: set[str] = set()
    for item in raw_prompts:
        if not isinstance(item, dict):
            raise PromptPackError("Cada prompt del pack debe ser un objeto")
        raw_source_id = item.get("source_id")
        if raw_source_id is not None and not isinstance(raw_source_id, str):
            raise PromptPackError("source_id debe ser texto o null")
        source_id = raw_source_id or ""
        if source_id and (len(source_id) > 80 or source_id in source_ids):
            raise PromptPackError("source_id repetido o no válido")
        if source_id:
            source_ids.add(source_id)
        try:
            clean = prompts.validate(item)
        except (KeyError, TypeError, prompts.PromptError) as exc:
            raise PromptPackError(f"Prompt no válido en el manifiesto: {exc}") from exc
        clean_prompts.append({"source_id": source_id or None, **clean})
    return {
        "schema_version": "1.0",
        "pack": {
            "id": pack_id,
            "name": name,
            "description": description,
            "version": version,
            "author": author,
        },
        "prompts": clean_prompts,
    }


def create_pack(
    db: Any,
    organization_id: str,
    user_id: str,
    name: str,
    description: str,
    prompt_ids: list[str],
    version: str = "1.0.0",
) -> dict[str, Any]:
    if not 1 <= len(prompt_ids) <= MAX_PACKS_PROMPTS or len(set(prompt_ids)) != len(prompt_ids):
        raise PromptPackError(f"Selecciona entre 1 y {MAX_PACKS_PROMPTS} prompts distintos")
    pack_id = f"org.{uuid.uuid4().hex}"
    entries = []
    for prompt_id in prompt_ids:
        prompt = prompts.get_prompt(db, organization_id, prompt_id)
        if prompt is None:
            raise PromptPackError("Uno o varios prompts no pertenecen a esta organización")
        entries.append({"source_id": prompt_id, **{k: prompt[k] for k in prompts.EDITABLE}})
    manifest = validate_manifest(
        {
            "schema_version": "1.0",
            "pack": {
                "id": pack_id,
                "name": name,
                "description": description,
                "version": version,
                "author": "Organización",
            },
            "prompts": entries,
        }
    )
    return _store_pack(db, organization_id, user_id, manifest)


def _store_pack(
    db: Any, organization_id: str, user_id: str, manifest: dict[str, Any]
) -> dict[str, Any]:
    pack = manifest["pack"]
    serialized = json.dumps(manifest, ensure_ascii=False)
    if len(serialized.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise PromptPackError("El manifiesto supera 1 MB al almacenarse")
    db.execute(
        """INSERT INTO prompt_packs
           (id, organization_id, pack_id, version, name, description, manifest, created_by)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            str(uuid.uuid4()),
            organization_id,
            pack["id"],
            pack["version"],
            pack["name"],
            pack["description"],
            serialized,
            user_id,
        ),
    )
    return {
        "id": pack["id"],
        "name": pack["name"],
        "description": pack["description"],
        "version": pack["version"],
        "prompt_count": len(manifest["prompts"]),
        "source": "organization",
    }


def import_pack(db: Any, organization_id: str, user_id: str, raw: Any) -> dict[str, Any]:
    manifest = validate_manifest(raw)
    pack = manifest["pack"]
    if pack["id"] == "official" or pack["id"].startswith("official."):
        raise PromptPackError("El espacio de identificadores official está reservado")
    exists = db.execute(
        "SELECT 1 FROM prompt_packs WHERE organization_id = ? AND pack_id = ? AND version = ?",
        (organization_id, pack["id"], pack["version"]),
    ).fetchone()
    if exists:
        raise PromptPackConflict("Ese pack y esa versión ya están importados")
    return _store_pack(db, organization_id, user_id, manifest)


def list_packs(db: Any, organization_id: str) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT pack_id, name, description, version, manifest, created_at "
        "FROM prompt_packs WHERE organization_id = ? ORDER BY name, version DESC",
        (organization_id,),
    ).fetchall()
    return [
        {
            "id": r["pack_id"],
            "name": r["name"],
            "description": r["description"],
            "version": r["version"],
            "prompt_count": len(json.loads(r["manifest"])["prompts"]),
            "created_at": r["created_at"],
            "source": "organization",
        }
        for r in rows
    ]


def get_pack(
    db: Any, organization_id: str, pack_id: str, version: str | None = None
) -> dict[str, Any] | None:
    row = db.execute(
        "SELECT manifest FROM prompt_packs WHERE organization_id = ? AND pack_id = ? "
        "AND (? IS NULL OR version = ?) ORDER BY created_at DESC LIMIT 1",
        (organization_id, pack_id, version, version),
    ).fetchone()
    return validate_manifest(json.loads(row["manifest"])) if row else None


def install_pack(
    db: Any,
    organization_id: str,
    user_id: str,
    raw: Any,
    conflict_strategy: str = "skip",
) -> dict[str, Any]:
    manifest = validate_manifest(raw)
    if conflict_strategy not in {"skip", "duplicate"}:
        raise PromptPackError("Estrategia de conflicto no válida")
    pack = manifest["pack"]
    previous = db.execute(
        "SELECT installed_prompt_ids, skipped_prompt_names FROM prompt_pack_installs "
        "WHERE organization_id = ? AND pack_id = ? AND version = ?",
        (organization_id, pack["id"], pack["version"]),
    ).fetchone()
    if previous:
        return {
            "installed_now": False,
            "installed_prompt_ids": json.loads(previous["installed_prompt_ids"]),
            "skipped_prompt_names": json.loads(previous["skipped_prompt_names"]),
        }

    installed: list[str] = []
    skipped: list[str] = []
    for item in manifest["prompts"]:
        data = {k: item[k] for k in prompts.EDITABLE}
        source_id = item.get("source_id") if pack["id"].startswith("official.") else None
        if (
            source_id
            and db.execute(
                "SELECT 1 FROM prompts WHERE organization_id = ? AND catalogue_id = ?",
                (organization_id, source_id),
            ).fetchone()
        ):
            skipped.append(data["name"])
            continue
        conflict = db.execute(
            "SELECT id FROM prompts WHERE organization_id = ? AND lower(name) = lower(?) LIMIT 1",
            (organization_id, data["name"]),
        ).fetchone()
        if conflict and conflict_strategy == "skip":
            skipped.append(data["name"])
            continue
        catalogue_id = source_id
        if conflict:
            base = data["name"][:110] + " (copia)"
            candidate = base
            index = 2
            while db.execute(
                "SELECT 1 FROM prompts WHERE organization_id = ? AND lower(name) = lower(?)",
                (organization_id, candidate),
            ).fetchone():
                suffix = f" (copia {index})"
                candidate = data["name"][: 120 - len(suffix)] + suffix
                index += 1
            data["name"] = candidate
            if not pack["id"].startswith("official."):
                catalogue_id = None
        created = prompts.create_prompt(
            db,
            organization_id,
            user_id,
            data,
            changelog=f"Instalado desde pack {pack['id']}@{pack['version']}",
            catalogue_id=catalogue_id,
        )
        installed.append(created["id"])
    db.execute(
        """INSERT INTO prompt_pack_installs
           (id, organization_id, pack_id, version, installed_prompt_ids,
            skipped_prompt_names, installed_by)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            str(uuid.uuid4()),
            organization_id,
            pack["id"],
            pack["version"],
            json.dumps(installed),
            json.dumps(skipped, ensure_ascii=False),
            user_id,
        ),
    )
    return {
        "installed_now": True,
        "installed_prompt_ids": installed,
        "skipped_prompt_names": skipped,
    }
