"""Herramientas de agentes en ejecución (Enterprise M6): el único punto que autoriza un paso de
herramienta y sus manejadores. Vive en la capa de aplicación porque combina el motor y el registro
de `agent_runtime` con los agentes y documentos de `personal_ai` (los productos no se importan
entre sí).

Al ejecutar cada paso, y no solo al crearlo, se comprueba (denegar por defecto):

1. la herramienta está registrada, su versión coincide con la del paso y está activa en la
   organización;
2. el agente de la ejecución la tiene concedida: la versión con la que se lanzó (agente de
   organización) o su perfil (agente integrado). Una herramienta sin herramienta de chat
   equivalente (p. ej. `python.run`) aún no se puede conceder;
3. quien lanzó la ejecución sigue siendo miembro con el permiso del contrato.

Después se valida la entrada, se ejecuta con el tiempo máximo del contrato y se valida la salida.
Un rechazo de la política es seguro (no se ejecutó nada) y no se reintenta en vano: un paso de
lectura puede repetirlo una vez y vuelve a denegarse.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable
from typing import Any

from nexaro_core.database import Database
from nexaro_core.organizations import get_membership, has_permission
from products.agent_runtime import tools
from products.agent_runtime.contracts import ToolContract
from products.agent_runtime.engine import ClaimedStep, StepOutcome
from products.agent_runtime.runner import Handler, StepFailedError
from products.personal_ai import documents
from products.personal_ai.agents import AGENTS

_CHAT_BY_TOOL = {tool: chat for chat, tool in tools.CHAT_TOOLS.items()}


def _agent_tools(db: sqlite3.Connection, run: sqlite3.Row) -> frozenset[str]:
    """Herramientas de chat concedidas al agente tal y como era al lanzar la ejecución."""
    if run["builtin_agent"] is not None:
        agent = AGENTS.get(run["builtin_agent"])
        return agent.tools if agent else frozenset()
    row = db.execute(
        "SELECT tools FROM agent_versions WHERE agent_id = ? AND organization_id = ?"
        " AND version = ?",
        (run["agent_id"], run["organization_id"], run["agent_version"]),
    ).fetchone()
    return frozenset(json.loads(row["tools"])) if row else frozenset()


def authorize(db: sqlite3.Connection, step: ClaimedStep) -> tuple[ToolContract, dict[str, Any]]:
    """Devuelve el contrato y los argumentos ya validados, o `StepFailedError` sin ejecutar nada."""
    request = step.input or {}
    try:
        contract = tools.REGISTRY.get(str(request.get("tool")))
    except tools.ToolNotFoundError:
        raise StepFailedError("tool_not_registered", not_applied=True) from None
    if step.kind != tools.STEP_PREFIX + contract.name or request.get("version") != contract.version:
        raise StepFailedError("tool_contract_mismatch", not_applied=True)
    if not tools.is_enabled(db, step.organization_id, contract):
        raise StepFailedError("tool_disabled", not_applied=True)

    run = db.execute(
        "SELECT organization_id, agent_id, agent_version, builtin_agent, triggered_by"
        " FROM agent_runs WHERE id = ? AND organization_id = ?",
        (step.run_id, step.organization_id),
    ).fetchone()
    chat = _CHAT_BY_TOOL.get(contract.name)
    if run is None or chat is None or chat not in _agent_tools(db, run):
        raise StepFailedError("agent_without_tool", not_applied=True)
    membership = (
        get_membership(db, run["triggered_by"], step.organization_id)
        if run["triggered_by"]
        else None
    )
    if membership is None or not has_permission(db, membership, contract.required_permission):
        raise StepFailedError("permission_denied", not_applied=True)

    args = request.get("args")
    if not isinstance(args, dict):
        raise StepFailedError("invalid_input", not_applied=True)
    try:
        tools.validate(contract.input_schema, args)
    except tools.ToolError:
        raise StepFailedError("invalid_input", not_applied=True) from None
    return contract, args


def _documents_search(db: sqlite3.Connection, organization_id: str, args: dict[str, Any]) -> Any:
    hits = documents.search(db, organization_id, args["query"], limit=args.get("limit", 5))
    return {
        "hits": [
            {
                "document_id": h.document_id,
                "title": h.title[:300],
                "ordinal": h.ordinal,
                "snippet": h.snippet[:2000],
            }
            for h in hits
        ]
    }


# Herramienta → función síncrona (db, organización, args) → salida. Solo lo que ya tiene manejador.
_IMPLEMENTATIONS: dict[str, Callable[[sqlite3.Connection, str, dict[str, Any]], Any]] = {
    "documents.search": _documents_search,
}


def handlers(database: Database) -> dict[str, Handler]:
    """Manejadores para el bucle (M4): uno por herramienta implementada, con su autorización."""

    def make(name: str) -> Handler:
        implementation = _IMPLEMENTATIONS[name]

        def call(step: ClaimedStep) -> tuple[ToolContract, Any]:
            with database.connect() as db:
                contract, args = authorize(db, step)
                return contract, implementation(db, step.organization_id, args)

        async def handle(step: ClaimedStep) -> StepOutcome:
            contract = tools.REGISTRY.get(name)
            try:
                _, output = await asyncio.wait_for(
                    asyncio.to_thread(call, step), timeout=contract.timeout_seconds
                )
            except asyncio.TimeoutError:
                raise StepFailedError(
                    "tool_timeout", not_applied=not contract.side_effects
                ) from None
            try:
                tools.validate(contract.output_schema, output)
            except tools.ToolError:
                # Pudo tener efecto: no se da por no aplicado.
                raise StepFailedError("invalid_output", not_applied=False) from None
            return StepOutcome(output=output)

        return handle

    return {tools.STEP_PREFIX + name: make(name) for name in _IMPLEMENTATIONS}
