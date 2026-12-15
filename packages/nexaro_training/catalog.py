"""Catálogo de fuentes y modelos base (`sources.json`) reflejado en la tabla `training_sources`.

El JSON versionado en git es la fuente de verdad; la tabla existe para que cada versión de dataset
apunte (FK) a la fuente y la licencia con que se importó. Una entrada que desaparece del catálogo
pasa a `quarantine`: no se borra (la referencian versiones antiguas) pero deja de poder usarse.
"""

import json
import sqlite3
from pathlib import Path
from typing import Any

CATALOG_PATH = Path(__file__).with_name("sources.json")


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def entries(catalog: dict[str, Any]) -> list[dict[str, Any]]:
    return [*catalog["sources"], *catalog["base_models"]]


def sync_catalog(db: sqlite3.Connection, catalog: dict[str, Any] | None = None) -> int:
    """Inserta o actualiza todas las entradas del catálogo. Devuelve cuántas hay."""
    catalog = catalog or load_catalog()
    rows = [
        (
            e["id"],
            e["name"],
            e["kind"],
            e["license"],
            e["commercial_use"],
            e["intended_use"],
            e["status"],
            json.dumps(e["areas"]),
            catalog["version"],
        )
        for e in entries(catalog)
    ]
    db.executemany(
        """
        INSERT INTO training_sources
            (id, name, kind, license, commercial_use, intended_use, status, areas, catalog_version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            name = excluded.name, kind = excluded.kind, license = excluded.license,
            commercial_use = excluded.commercial_use, intended_use = excluded.intended_use,
            status = excluded.status, areas = excluded.areas,
            catalog_version = excluded.catalog_version, synced_at = CURRENT_TIMESTAMP
        """,
        rows,
    )
    ids = [row[0] for row in rows]
    marks = ", ".join("?" for _ in ids)
    db.execute(
        f"UPDATE training_sources SET status = 'quarantine', synced_at = CURRENT_TIMESTAMP"  # noqa: S608  # nosec B608 - solo marcadores
        f" WHERE status <> 'quarantine' AND id NOT IN ({marks})",
        ids,
    )
    return len(rows)
