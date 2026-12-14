"""Servidores MCP en contenedores propios (Enterprise M6b, ADR-EAP-005).

Cada servidor MCP corre en su contenedor (declarado en Compose por quien administra la instancia)
y expone su transporte stdio por un socket Unix en un volumen que solo comparte con el backend
(`infrastructure/mcp/bridge.py`). Aquí:

- **Configuración** (`MCP_SERVERS`): solo rutas de socket bajo `/run/mcp/`. Nada de URLs ni de
  host:puerto: sin red entre el backend y los servidores, y sin superficie SSRF.
- **Cliente:** JSON-RPC 2.0 delimitado por líneas, una conexión por operación (`initialize` y
  después la llamada). Con tiempo máximo y límite de tamaño por línea.
- **Descubrimiento y clasificación:** `tools/list` registra o actualiza filas en `mcp_tools` como
  `unclassified`. Si el esquema de entrada de una herramienta clasificada cambia, vuelve a
  `unclassified` y pierde su contrato. Solo una persona convierte una herramienta en
  `ToolContract` (`classify`), y desde ese momento pasa por el mismo registro, la misma activación
  por organización (desactivada por defecto) y la misma autorización que las demás.
"""

from __future__ import annotations

import json
import re
import socket
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from products.agent_runtime.contracts import NAME_PATTERN, RiskLevel, ToolCategory, ToolContract
from products.agent_runtime.tools import ToolError, check_schema

SOCKET_ROOT = Path("/run/mcp")
PROTOCOL_VERSION = "2025-06-18"
MAX_LINE = 1 << 20  # 1 MiB por mensaje
MAX_TEXT = 32768
MAX_TOOLS = 200
_SERVER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_NAME = re.compile(NAME_PATTERN)

# Salida común de toda herramienta MCP en NEXARO: el texto de su respuesta y si es un error.
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "maxLength": MAX_TEXT},
        "is_error": {"type": "boolean"},
    },
    "required": ["text", "is_error"],
}


class McpConfigError(ValueError):
    pass


class McpUnavailableError(RuntimeError):
    """No se pudo hablar con el servidor antes de pedir nada: con certeza, sin efecto."""


class McpProtocolError(RuntimeError):
    """El servidor respondió mal o tarde después de la llamada: el efecto es incierto."""


def parse_servers(value: str, root: Path | None = None) -> dict[str, Path]:
    """`nombre=/run/mcp/nombre/server.sock,otro=...`. Rechaza todo lo que no sea un socket bajo
    `root` (por defecto `SOCKET_ROOT`): URLs, host:puerto, rutas relativas o con `..`."""
    root = root or SOCKET_ROOT
    servers: dict[str, Path] = {}
    for item in filter(None, (part.strip() for part in value.split(","))):
        name, sep, raw = item.partition("=")
        name = name.strip()
        if not sep or not _SERVER.match(name):
            raise McpConfigError(f"Servidor MCP con nombre no válido: {name!r}")
        path = Path(raw.strip())
        if (
            not path.is_absolute()
            or ".." in path.parts
            or path.suffix != ".sock"
            or root not in path.parents
        ):
            raise McpConfigError(f"El servidor MCP {name} debe ser un socket bajo {root}/")
        if name in servers:
            raise McpConfigError(f"Servidor MCP duplicado: {name}")
        servers[name] = path
    return servers


@dataclass
class McpClient:
    path: Path
    timeout: float = 10.0

    def _request(self, method: str, params: dict[str, Any]) -> Any:
        try:
            conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            conn.settimeout(self.timeout)
            conn.connect(str(self.path))
        except OSError as error:
            raise McpUnavailableError(str(error)) from None
        with conn, conn.makefile("rwb") as stream:
            try:
                self._send(
                    stream,
                    1,
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "nexaro", "version": "1"},
                    },
                )
                self._read(stream, 1)
                stream.write(
                    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode()
                    + b"\n"
                )
            except (OSError, McpProtocolError) as error:
                raise McpUnavailableError(f"initialize: {error}") from None
            # A partir de aquí la petición sale: un fallo ya no garantiza que no tuviera efecto.
            try:
                self._send(stream, 2, method, params)
                return self._read(stream, 2)
            except OSError as error:
                raise McpProtocolError(str(error)) from None

    @staticmethod
    def _send(stream: Any, request_id: int, method: str, params: dict[str, Any]) -> None:
        message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        stream.write(json.dumps(message, separators=(",", ":")).encode() + b"\n")
        stream.flush()

    @staticmethod
    def _read(stream: Any, request_id: int) -> Any:
        while True:  # se ignoran notificaciones del servidor hasta la respuesta
            line = stream.readline(MAX_LINE + 1)
            if not line:
                raise McpProtocolError("conexión cerrada")
            if len(line) > MAX_LINE:
                raise McpProtocolError("mensaje demasiado grande")
            try:
                message = json.loads(line)
            except ValueError:
                raise McpProtocolError("JSON no válido") from None
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue
            if "error" in message:
                raise McpProtocolError(str(message["error"].get("message", "error"))[:200])
            return message.get("result")

    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(10):  # páginas
            result = self._request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(result.get("tools", []))
            cursor = result.get("nextCursor")
            if not cursor or len(tools) >= MAX_TOOLS:
                break
        return tools[:MAX_TOOLS]

    def call_tool(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        result = self._request("tools/call", {"name": tool, "arguments": args})
        if not isinstance(result, dict):
            raise McpProtocolError("respuesta sin resultado")
        text = "\n".join(
            str(part.get("text", ""))
            for part in result.get("content", [])
            if isinstance(part, dict) and part.get("type") == "text"
        )
        return {"text": text[:MAX_TEXT], "is_error": bool(result.get("isError", False))}


# --- descubrimiento y clasificación ----------------------------------------------------------


def contract_name(server: str, tool: str) -> str | None:
    name = f"mcp.{server}.{tool}"
    return name if _NAME.match(name) else None


def discover(db: sqlite3.Connection, server: str, listed: list[dict[str, Any]]) -> dict[str, int]:
    """Registra lo que devolvió `tools/list`. Devuelve cuántas nuevas, cambiadas y sin soporte."""
    counts = {"new": 0, "changed": 0, "unsupported": 0}
    for item in listed:
        tool = str(item.get("name", ""))[:128]
        name = contract_name(server, tool)
        schema = item.get("inputSchema") or {"type": "object"}
        reason = None
        if name is None:
            name, reason = f"mcp.{server}.invalid.{len(tool)}"[:64], "nombre no válido en NEXARO"
        else:
            try:
                check_schema(schema)
            except ToolError as error:
                reason = str(error)[:300]
        schema_json = json.dumps(schema, sort_keys=True)
        status = "unsupported" if reason else "unclassified"
        row = db.execute(
            "SELECT input_schema, status FROM mcp_tools WHERE server = ? AND tool = ?",
            (server, tool),
        ).fetchone()
        if row is None:
            db.execute(
                "INSERT INTO mcp_tools (name, server, tool, description, input_schema, status,"
                " unsupported_reason) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    server,
                    tool,
                    str(item.get("description", ""))[:2000] or None,
                    schema_json,
                    status,
                    reason,
                ),
            )
            counts["unsupported" if reason else "new"] += 1
        elif row["input_schema"] != schema_json:
            # Otro esquema = otra herramienta a efectos de revisión: pierde su contrato.
            db.execute(
                "UPDATE mcp_tools SET input_schema = ?, status = ?, unsupported_reason = ?,"
                " contract_json = NULL, classified_by = NULL, classified_at = NULL,"
                " version = version + 1 WHERE server = ? AND tool = ?",
                (schema_json, status, reason, server, tool),
            )
            counts["changed"] += 1
    return counts


def classify(
    db: sqlite3.Connection, name: str, fields: dict[str, Any], user_id: str
) -> ToolContract:
    """Decisión humana: categoría, riesgo, efectos, idempotencia, permiso y tiempo máximo. Las
    reglas del contrato se aplican (p. ej. una herramienta que escribe tiene efectos)."""
    row = db.execute(
        "SELECT name, input_schema, status, version FROM mcp_tools WHERE name = ?", (name,)
    ).fetchone()
    if row is None:
        raise LookupError(name)
    if row["status"] == "unsupported":
        raise ToolError("Herramienta sin soporte: su esquema o su nombre no se pueden validar")
    try:
        contract = ToolContract(
            name=name,
            version=row["version"],
            category=ToolCategory(fields["category"]),
            risk=RiskLevel(int(fields["risk"])),
            side_effects=bool(fields["side_effects"]),
            idempotent=bool(fields["idempotent"]),
            required_permission=fields["required_permission"],
            timeout_seconds=float(fields["timeout_seconds"]),
            input_schema=json.loads(row["input_schema"]),
            output_schema=OUTPUT_SCHEMA,
        )
    except (KeyError, ValueError) as error:
        raise ToolError(f"Clasificación no válida: {str(error)[:200]}") from None
    db.execute(
        "UPDATE mcp_tools SET status = 'classified', contract_json = ?, classified_by = ?,"
        " classified_at = CURRENT_TIMESTAMP WHERE name = ?",
        (contract.model_dump_json(), user_id, name),
    )
    return contract


def list_tools(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT name, server, tool, description, status, unsupported_reason, version,"
        " contract_json, classified_at FROM mcp_tools ORDER BY name"
    ).fetchall()
    return [
        {
            **{k: r[k] for k in r.keys() if k != "contract_json"},  # noqa: SIM118 - Row
            "contract": json.loads(r["contract_json"]) if r["contract_json"] else None,
        }
        for r in rows
    ]


def classified(db: sqlite3.Connection, name: str) -> tuple[ToolContract, str, str] | None:
    """Contrato, servidor y nombre original de una herramienta MCP clasificada."""
    row = db.execute(
        "SELECT server, tool, contract_json FROM mcp_tools"
        " WHERE name = ? AND status = 'classified'",
        (name,),
    ).fetchone()
    if row is None:
        return None
    return ToolContract.model_validate_json(row["contract_json"]), row["server"], row["tool"]
