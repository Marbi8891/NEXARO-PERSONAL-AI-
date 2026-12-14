"""Registro de agentes de organización (Enterprise M2): compone los agentes de `personal_ai`
(metadatos, herramientas, uso en el chat) con las versiones de `agent_runtime.registry`.

Vive en la capa de aplicación porque los productos no se importan entre sí
(tests/unit/test_architecture.py). Todas las funciones esperan una transacción de escritura
abierta: el agente y su versión se escriben juntos o no se escriben.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from products.agent_runtime import registry, tools
from products.personal_ai import org_agents as store
from products.personal_ai.custom_agents import AgentValidationError, validate_agent_data

ENTERPRISE_FIELDS = (
    "role",
    "capabilities",
    "autonomy_level",
    "execution_limits",
    "registry_tools",
)


class AgentInUseError(Exception):
    """El agente tiene ejecuciones: se desactiva, no se borra."""


def _validate(db: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    clean = validate_agent_data(data)
    try:
        extra = registry.validate_enterprise_fields(
            data, clean["tools"], lambda name: tools.get_contract(db, name)
        )
    except registry.RegistryValidationError as error:
        raise AgentValidationError(str(error)) from None
    return {**clean, **extra}


def create(
    db: sqlite3.Connection, organization_id: str, user_id: str, data: dict[str, Any]
) -> dict[str, Any]:
    clean = _validate(db, data)
    agent_id = store.create_agent(db, organization_id, user_id, data, role=clean["role"])
    registry.insert_version(db, organization_id, agent_id, 1, clean, user_id)
    return store.get_agent(db, organization_id, agent_id)


def update(
    db: sqlite3.Connection,
    organization_id: str,
    agent_id: str,
    changes: dict[str, Any],
    user_id: str,
) -> dict[str, Any]:
    """Metadatos en el sitio; un cambio de comportamiento crea una versión nueva."""
    current = store.get_agent(db, organization_id, agent_id)
    merged = store.merge_changes(current, changes)
    for field in ENTERPRISE_FIELDS:
        merged[field] = changes.get(field, current[field])
    clean = _validate(db, merged)
    version = current["version"]
    if registry.behaviour(clean) != registry.behaviour(current):
        version += 1
        registry.insert_version(db, organization_id, agent_id, version, clean, user_id)
    core = {k: v for k, v in changes.items() if k not in ENTERPRISE_FIELDS}
    store.update_agent(db, organization_id, agent_id, core, role=clean["role"], version=version)
    return store.get_agent(db, organization_id, agent_id)


def duplicate(
    db: sqlite3.Connection, organization_id: str, user_id: str, agent_id: str
) -> dict[str, Any]:
    """La copia nace desactivada, en su versión 1, con el comportamiento vigente del original."""
    source = store.get_agent(db, organization_id, agent_id)
    data = {k: source[k] for k in (*store.FIELDS, *ENTERPRISE_FIELDS) if k != "name"}
    name = store.copy_name(db, organization_id, source)
    return create(db, organization_id, user_id, {**data, "name": name, "status": "disabled"})


def delete(db: sqlite3.Connection, organization_id: str, agent_id: str) -> None:
    """Un agente con ejecuciones no se borra: perdería la versión con la que trabajaron."""
    if registry.has_runs(db, organization_id, agent_id):
        raise AgentInUseError
    store.delete_agent(db, organization_id, agent_id)
