"""Protocolo de los sockets Unix internos (ejecutor y controller, ADR-0051 y ADR-0052).

Una petición por conexión. Cada mensaje es una longitud de 4 bytes (big endian) seguida de JSON
UTF-8. Vive en ``nexaro_core`` porque lo comparten dos productos (``agent_runtime`` y
``control_center``), que no pueden importarse entre sí.
"""

from __future__ import annotations

import json
import socket
import struct
from typing import Any

PROTOCOL_VERSION = 1
MAX_REQUEST_BYTES = 64 * 1024
_HEADER = struct.Struct(">I")


class IpcError(Exception):
    """Fallo de transporte o de formato en un socket interno."""


def send_message(sock: socket.socket, payload: dict[str, Any], limit: int) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode()
    if len(data) > limit:
        raise IpcError("Mensaje demasiado grande")
    sock.sendall(_HEADER.pack(len(data)) + data)


def recv_message(sock: socket.socket, limit: int) -> dict[str, Any]:
    header = _recv_exact(sock, _HEADER.size)
    (size,) = _HEADER.unpack(header)
    if size > limit:
        raise IpcError("Mensaje demasiado grande")
    message = json.loads(_recv_exact(sock, size))
    if not isinstance(message, dict):
        raise IpcError("Mensaje inválido")
    return message


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(min(65536, size - len(chunks)))
        if not chunk:
            raise IpcError("Conexión cerrada")
        chunks += chunk
    return bytes(chunks)
