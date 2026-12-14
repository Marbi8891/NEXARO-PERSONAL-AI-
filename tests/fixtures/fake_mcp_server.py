"""Servidor MCP falso por stdio para los tests de M6b. Lee su catálogo de un JSON (argv[1]) en
cada arranque, así un test puede cambiar el esquema de una herramienta entre conexiones."""

import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    catalog = json.load(source)


def reply(message_id: object, result: object) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": message_id, "result": result}) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    message = json.loads(line)
    method, message_id = message.get("method"), message.get("id")
    if method == "initialize":
        reply(
            message_id,
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake", "version": "1"},
            },
        )
    elif method == "tools/list":
        # Una notificación antes de la respuesta: el cliente debe ignorarla.
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"}) + "\n")
        reply(message_id, {"tools": catalog["tools"]})
    elif method == "tools/call":
        name, args = message["params"]["name"], message["params"]["arguments"]
        if name == "fail":
            reply(message_id, {"content": [{"type": "text", "text": "falló"}], "isError": True})
        else:
            reply(
                message_id, {"content": [{"type": "text", "text": "eco: " + args.get("text", "")}]}
            )
