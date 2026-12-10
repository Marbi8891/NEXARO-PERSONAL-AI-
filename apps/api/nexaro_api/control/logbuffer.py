"""Búfer en memoria con los últimos registros del backend, para «Logs y diagnóstico».

El backend escribe sus logs en stdout (los recoge Docker) y no puede leerlos después. Este
manejador guarda los últimos N registros ya redactados para consultarlos y filtrarlos desde el
Control Center. Se pierde al reiniciar: para lo anterior están los logs del contenedor, que se
piden al controller.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any

from nexaro_core.observability.logs import redact, request_id_var, scrub

__all__ = ["LEVELS", "LogBuffer", "current", "install", "level_number", "scrub"]

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def level_number(name: str) -> int:
    return logging.getLevelName(name.upper()) if name.upper() in LEVELS else 0


def _haystack(entry: dict[str, Any]) -> str:
    """Texto en el que busca el filtro: el mensaje y los campos (ruta, estado...) ya redactados."""
    fields = entry.get("fields") or {}
    return " ".join([entry["message"], *(f"{k}={v}" for k, v in fields.items())]).lower()


class LogBuffer(logging.Handler):
    def __init__(self, capacity: int = 2000) -> None:
        super().__init__(level=logging.INFO)
        self._lock_buf = threading.Lock()
        self._records: deque[dict[str, Any]] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry: dict[str, Any] = {
                "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                    timespec="milliseconds"
                ),
                "level": record.levelname,
                "logger": record.name,
                "message": scrub(str(redact(record.getMessage()))),
                "request_id": getattr(record, "request_id", None) or request_id_var.get(),
            }
            fields = getattr(record, "fields", None)
            if isinstance(fields, dict):
                entry["fields"] = redact(fields)
            if record.exc_info and record.exc_info[0] is not None:
                entry["exception"] = record.exc_info[0].__name__  # solo el tipo, sin traza
            with self._lock_buf:
                self._records.append(entry)
        except Exception:
            self.handleError(record)

    def query(
        self,
        *,
        level: str | None = None,
        text: str | None = None,
        logger: str | None = None,
        request_id: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        minimum = level_number(level) if level else 0
        needle = text.lower() if text else None
        with self._lock_buf:
            records = list(self._records)
        result = []
        for entry in reversed(records):  # más recientes primero
            if minimum and level_number(entry["level"]) < minimum:
                continue
            if logger and not entry["logger"].startswith(logger):
                continue
            if request_id and entry["request_id"] != request_id:
                continue
            if since and entry["ts"] < since:
                continue
            if until and entry["ts"] > until:
                continue
            if needle and needle not in _haystack(entry):
                continue
            result.append(entry)
            if len(result) >= limit:
                break
        return result

    def counts_since(self, since: str) -> dict[str, int]:
        with self._lock_buf:
            records = list(self._records)
        counts = {"WARNING": 0, "ERROR": 0, "CRITICAL": 0}
        for entry in records:
            if entry["ts"] >= since and entry["level"] in counts:
                counts[entry["level"]] += 1
        return counts


_buffer: LogBuffer | None = None


def current() -> LogBuffer | None:
    return _buffer


def install(capacity: int = 2000) -> LogBuffer:
    """Un solo búfer por proceso, colgado del logger `nexaro` (idempotente). Se llama después de
    `configure_logging`, que sustituye los manejadores de ese logger."""
    global _buffer
    if _buffer is None:
        _buffer = LogBuffer(capacity)
    root = logging.getLogger("nexaro")
    if _buffer not in root.handlers:
        root.addHandler(_buffer)
    return _buffer
