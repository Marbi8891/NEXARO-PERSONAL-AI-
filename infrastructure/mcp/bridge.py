"""Puente stdio ↔ socket Unix para un servidor MCP en su propio contenedor (ADR-EAP-005).

Uso dentro del contenedor del servidor (solo biblioteca estándar de Python 3.10+):

    python3 /bridge/bridge.py /run/mcp/server.sock -- <comando del servidor MCP> [args...]

Por cada conexión arranca un proceso del servidor y copia líneas en los dos sentidos hasta que
cualquiera de los dos cierra; después termina el proceso. Sin estado entre conexiones: el backend
abre una por operación. Como mucho `MAX_CLIENTS` a la vez.

El socket se crea con permisos 0666 dentro de un volumen que SOLO comparten este contenedor y el
backend: quien no monta el volumen no lo ve. Sin red: el backend nunca habla con el servidor por
TCP.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading

MAX_CLIENTS = 4
MAX_LINE = 1 << 20
_slots = threading.BoundedSemaphore(MAX_CLIENTS)


def _pump_to_process(conn: socket.socket, proc: subprocess.Popen[bytes]) -> None:
    assert proc.stdin is not None
    with conn.makefile("rb") as reader:
        for line in iter(lambda: reader.readline(MAX_LINE + 1), b""):
            if len(line) > MAX_LINE:
                break
            proc.stdin.write(line)
            proc.stdin.flush()
    proc.stdin.close()


def _serve(conn: socket.socket, command: list[str]) -> None:
    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(  # noqa: S603 - comando fijo del propio contenedor
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
        assert proc.stdout is not None
        threading.Thread(target=_pump_to_process, args=(conn, proc), daemon=True).start()
        for line in iter(lambda: proc.stdout.readline(MAX_LINE + 1), b""):  # type: ignore[union-attr]
            if len(line) > MAX_LINE:
                break
            conn.sendall(line)
    except (OSError, BrokenPipeError):
        pass
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        conn.close()
        _slots.release()


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("uso: bridge.py SOCKET -- COMANDO [ARGS...]", file=sys.stderr)
        return 2
    path, command = argv[1], argv[3:]
    if os.path.exists(path):
        os.unlink(path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    os.chmod(path, 0o666)  # noqa: S103 - volumen compartido solo con el backend
    server.listen(MAX_CLIENTS)
    while True:
        conn, _ = server.accept()
        if not _slots.acquire(blocking=False):
            conn.close()
            continue
        threading.Thread(target=_serve, args=(conn, command), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
