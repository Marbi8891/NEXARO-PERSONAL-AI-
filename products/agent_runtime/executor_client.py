"""Cliente del servicio ejecutor (APEX M3, opción B) y protocolo común.

El backend nunca ejecuta procesos: envía la petición al servicio ``executor`` por un socket Unix
en un volumen compartido. Ese servicio corre en otro contenedor, sin red, con otro uid, sin el
volumen de datos y con Landlock por ejecución (docs/security/AGENT_EXECUTOR.md).

Protocolo: una petición por conexión. Cada mensaje es una longitud de 4 bytes (big endian)
seguida de JSON UTF-8.
"""

from __future__ import annotations

import base64
import json
import socket
import struct
from dataclasses import dataclass
from typing import Any

PROTOCOL_VERSION = 1
MAX_REQUEST_BYTES = 64 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_HEADER = struct.Struct(">I")


class ExecutorError(Exception):
    """Fallo al hablar con el ejecutor."""


class ExecutorUnavailable(ExecutorError):
    """No hay ejecutor escuchando o no responde a tiempo."""


class ExecutorRejected(ExecutorError):
    """El ejecutor rechazó la petición; ``code`` es estable para mapearlo a HTTP."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ExecResult:
    exit_code: int | None
    signal: int | None
    stdout: bytes
    stderr: bytes
    truncated: bool
    timed_out: bool
    duration_seconds: float


def send_message(sock: socket.socket, payload: dict[str, Any], limit: int) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode()
    if len(data) > limit:
        raise ExecutorError("Mensaje demasiado grande")
    sock.sendall(_HEADER.pack(len(data)) + data)


def recv_message(sock: socket.socket, limit: int) -> dict[str, Any]:
    header = _recv_exact(sock, _HEADER.size)
    (size,) = _HEADER.unpack(header)
    if size > limit:
        raise ExecutorError("Mensaje demasiado grande")
    message = json.loads(_recv_exact(sock, size))
    if not isinstance(message, dict):
        raise ExecutorError("Mensaje inválido")
    return message


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = sock.recv(min(65536, size - len(chunks)))
        if not chunk:
            raise ExecutorError("Conexión cerrada")
        chunks += chunk
    return bytes(chunks)


def call(socket_path: str, payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(socket_path)
            send_message(sock, {"v": PROTOCOL_VERSION, **payload}, MAX_REQUEST_BYTES)
            response = recv_message(sock, MAX_RESPONSE_BYTES)
    except (FileNotFoundError, ConnectionRefusedError, TimeoutError, OSError) as exc:
        raise ExecutorUnavailable(type(exc).__name__) from None
    except (ExecutorError, ValueError) as exc:
        raise ExecutorUnavailable(f"Respuesta inválida: {exc}") from None
    if not response.get("ok"):
        raise ExecutorRejected(str(response.get("error", "unknown")))
    return response


def status(socket_path: str, *, timeout: float = 5.0) -> dict[str, Any]:
    """Atestación del sandbox que el propio ejecutor comprueba al arrancar."""
    result: dict[str, Any] = call(socket_path, {"op": "status"}, timeout=timeout)["status"]
    return result


def run(
    socket_path: str,
    *,
    workspace_key: str,
    argv: list[str],
    timeout_seconds: float,
    max_output_bytes: int,
) -> ExecResult:
    response = call(
        socket_path,
        {
            "op": "run",
            "workspace": workspace_key,
            "argv": argv,
            "limits": {"timeout_seconds": timeout_seconds, "max_output_bytes": max_output_bytes},
        },
        # El ejecutor atiende de una en una: margen para la cola y la respuesta.
        timeout=timeout_seconds + 30,
    )
    r = response["result"]
    return ExecResult(
        exit_code=r["exit_code"],
        signal=r["signal"],
        stdout=base64.b64decode(r["stdout"]),
        stderr=base64.b64decode(r["stderr"]),
        truncated=bool(r["truncated"]),
        timed_out=bool(r["timed_out"]),
        duration_seconds=float(r["duration_seconds"]),
    )
