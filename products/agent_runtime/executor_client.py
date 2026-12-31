"""Cliente del servicio ejecutor (APEX M3, opción B) y protocolo común.

El backend nunca ejecuta procesos: envía la petición al servicio ``executor`` por un socket Unix
en un volumen compartido. Ese servicio corre en otro contenedor, sin red, con otro uid, sin el
volumen de datos y con Landlock por ejecución (docs/security/AGENT_EXECUTOR.md).

Protocolo: una petición por conexión. Cada mensaje es una longitud de 4 bytes (big endian)
seguida de JSON UTF-8.
"""

from __future__ import annotations

import base64
import socket
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

# El transporte es común con el controller (ADR-0052): vive en nexaro_core.ipc.
from nexaro_core.ipc import (
    MAX_REQUEST_BYTES,
    PROTOCOL_VERSION,
    recv_message,
    send_message,
)
from nexaro_core.ipc import IpcError as ExecutorError

__all__ = [
    "MAX_REQUEST_BYTES",
    "MAX_RESPONSE_BYTES",
    "PROTOCOL_VERSION",
    "ExecResult",
    "ExecutorError",
    "ExecutorRejected",
    "ExecutorUnavailable",
    "call",
    "recv_message",
    "send_message",
    "status",
]

MAX_RESPONSE_BYTES = 4 * 1024 * 1024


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


def call(socket_path: str, payload: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(socket_path)
            # El servidor puede rechazar por uid y cerrar sin leer la petición. El envío falla, pero
            # su respuesta ya está en el socket: se lee igual. Si no hay, se trata como caída.
            with suppress(BrokenPipeError, ConnectionResetError):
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
