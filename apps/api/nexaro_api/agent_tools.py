"""Herramientas de agentes en ejecución (Enterprise M6): el único punto que autoriza un paso de
herramienta y sus manejadores. Vive en la capa de aplicación porque combina el motor y el registro
de `agent_runtime` con los agentes y documentos de `personal_ai` (los productos no se importan
entre sí).

Al ejecutar cada paso, y no solo al crearlo, se comprueba (denegar por defecto):

1. la herramienta está registrada, su versión coincide con la del paso y está activa en la
   organización;
2. el agente de la ejecución la tiene concedida: como herramienta de chat (`tools`) o como
   herramienta del registro (`registry_tools`, M6b) en la versión con la que se lanzó. Un agente
   integrado solo tiene sus herramientas de chat;
3. quien lanzó la ejecución sigue siendo miembro con el permiso del contrato.

Después se valida la entrada, se ejecuta con el tiempo máximo del contrato y se valida la salida.
Un rechazo de la política es seguro (no se ejecutó nada) y no se reintenta en vano: un paso de
lectura puede repetirlo una vez y vuelve a denegarse.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from nexaro_core.database import Database
from nexaro_core.organizations import get_membership, has_permission
from products.agent_runtime import mcp, tools
from products.agent_runtime.contracts import ToolContract
from products.agent_runtime.engine import ClaimedStep, StepOutcome
from products.agent_runtime.runner import Handler, StepFailedError
from products.personal_ai import documents
from products.personal_ai.agents import AGENTS


def _granted(db: sqlite3.Connection, run: sqlite3.Row) -> frozenset[str]:
    """Herramientas del registro concedidas al agente tal y como era al lanzar la ejecución."""
    if run["builtin_agent"] is not None:
        agent = AGENTS.get(run["builtin_agent"])
        builtin_tools = agent.tools if agent else frozenset()
        return frozenset(tools.CHAT_TOOLS[t] for t in builtin_tools if t in tools.CHAT_TOOLS)
    row = db.execute(
        "SELECT tools, registry_tools FROM agent_versions WHERE agent_id = ?"
        " AND organization_id = ? AND version = ?",
        (run["agent_id"], run["organization_id"], run["agent_version"]),
    ).fetchone()
    if row is None:
        return frozenset()
    chat = {tools.CHAT_TOOLS[t] for t in json.loads(row["tools"]) if t in tools.CHAT_TOOLS}
    return frozenset(chat | set(json.loads(row["registry_tools"])))


def authorize(db: sqlite3.Connection, step: ClaimedStep) -> tuple[ToolContract, dict[str, Any]]:
    """Devuelve el contrato y los argumentos ya validados, o `StepFailedError` sin ejecutar nada."""
    request = step.input or {}
    try:
        contract = tools.get_contract(db, str(request.get("tool")))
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
    if run is None or contract.name not in _granted(db, run):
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


def _run_tool(
    name: str,
    implementation: Callable[[ClaimedStep, ToolContract, dict[str, Any]], Any],
    database: Database,
) -> Handler:
    """Autoriza en la base, ejecuta con el tiempo máximo del contrato y valida la salida."""

    def call(step: ClaimedStep) -> tuple[ToolContract, Any]:
        with database.connect() as db:
            contract, args = authorize(db, step)
        return contract, implementation(step, contract, args)

    async def handle(step: ClaimedStep) -> StepOutcome:
        with database.connect() as db:
            try:
                limit = tools.get_contract(db, name).timeout_seconds
            except tools.ToolNotFoundError:
                raise StepFailedError("tool_not_registered", not_applied=True) from None
        try:
            contract, output = await asyncio.wait_for(asyncio.to_thread(call, step), limit)
        except asyncio.TimeoutError:
            raise StepFailedError("tool_timeout", not_applied=False) from None
        try:
            tools.validate(contract.output_schema, output)
        except tools.ToolError:
            # Pudo tener efecto: no se da por no aplicado.
            raise StepFailedError("invalid_output", not_applied=False) from None
        return StepOutcome(output=output)

    return handle


class ToolHandlers(Mapping[str, Handler]):
    """Manejadores para el bucle (M4): los integrados por nombre y, para `tool:mcp.*`, uno
    construido al vuelo con el servidor de la herramienta clasificada."""

    def __init__(
        self,
        database: Database,
        servers: Mapping[str, Path],
        extra: Mapping[str, Handler] | None = None,
    ) -> None:
        self.database = database
        self.servers = dict(servers)
        # Otros flujos del motor que no son herramientas (p. ej. la auditoría de la Fábrica).
        self.builtin: dict[str, Handler] = dict(extra or {})
        for name, fn in _IMPLEMENTATIONS.items():
            self.builtin[tools.STEP_PREFIX + name] = _run_tool(
                name, _builtin(database, fn), database
            )

    def __getitem__(self, kind: str) -> Handler:
        if kind in self.builtin:
            return self.builtin[kind]
        name = kind.removeprefix(tools.STEP_PREFIX)
        if kind.startswith(tools.STEP_PREFIX) and name.startswith(tools.MCP_PREFIX):
            return _run_tool(name, self._call_mcp, self.database)
        raise KeyError(kind)

    def __iter__(self) -> Iterator[str]:
        return iter(self.builtin)

    def __len__(self) -> int:
        return len(self.builtin)

    def _call_mcp(self, step: ClaimedStep, contract: ToolContract, args: dict[str, Any]) -> Any:
        with self.database.connect() as db:
            found = mcp.classified(db, contract.name)
        if found is None or found[1] not in self.servers:
            raise StepFailedError("mcp_server_not_configured", not_applied=True)
        _, server, tool = found
        client = mcp.McpClient(self.servers[server], timeout=contract.timeout_seconds)
        try:
            result = client.call_tool(tool, args)
        except mcp.McpUnavailableError:
            raise StepFailedError("mcp_unavailable", not_applied=True) from None
        except mcp.McpProtocolError:
            raise StepFailedError("mcp_protocol_error", not_applied=False) from None
        if result["is_error"]:
            # El servidor ejecutó y devolvió error: con efectos, incierto.
            raise StepFailedError("mcp_tool_error", not_applied=not contract.side_effects)
        return result


def _builtin(
    database: Database, fn: Callable[[sqlite3.Connection, str, dict[str, Any]], Any]
) -> Callable[[ClaimedStep, ToolContract, dict[str, Any]], Any]:
    def run(step: ClaimedStep, contract: ToolContract, args: dict[str, Any]) -> Any:
        with database.connect() as db:
            return fn(db, step.organization_id, args)

    return run


def handlers(
    database: Database,
    servers: Mapping[str, Path] | None = None,
    extra: Mapping[str, Handler] | None = None,
) -> ToolHandlers:
    return ToolHandlers(database, servers or {}, extra)
