"""Cliente síncrono mínimo de la API de Ollama para publicar adaptadores (ADR-TRAIN-005).

El proveedor del AI Gateway es asíncrono y está pensado para inferencia; publicar es una operación
de administración puntual desde la CLI. Solo usa las llamadas documentadas de Ollama:
HEAD/POST /api/blobs/<digest>, POST /api/show, POST /api/create y DELETE /api/delete.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx

TIMEOUT = httpx.Timeout(30.0, read=900.0)


class OllamaError(RuntimeError):
    """Mensaje apto para el administrador."""


class Ollama:
    def __init__(self, base_url: str, client: httpx.Client | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._http = client or httpx.Client(timeout=TIMEOUT)

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._http.request(method, f"{self._base}{path}", **kwargs)
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama no responde en {self._base}: {exc}") from None

    def has_model(self, name: str) -> bool:
        response = self._call("POST", "/api/show", json={"model": name})
        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise OllamaError(f"Ollama respondió {response.status_code} al consultar {name}")
        return True

    def push_blob(self, path: Path, sha256: str) -> str:
        """Sube el fichero si Ollama no lo tiene ya. Devuelve su digest («sha256:…»)."""
        digest = f"sha256:{sha256}"
        if self._call("HEAD", f"/api/blobs/{digest}").status_code == 200:
            return digest

        def chunks() -> Iterator[bytes]:
            with path.open("rb") as handle:
                yield from iter(lambda: handle.read(1024 * 1024), b"")

        response = self._call("POST", f"/api/blobs/{digest}", content=chunks())
        if response.status_code not in (200, 201):
            raise OllamaError(f"Ollama rechazó el fichero ({response.status_code})")
        return digest

    def create(self, name: str, base: str, adapter_digest: str) -> None:
        body = {
            "model": name,
            "from": base,
            "adapters": {"adapter.gguf": adapter_digest},
            "stream": False,
        }
        response = self._call("POST", "/api/create", json=body)
        if response.status_code >= 400:
            detail = response.text[:300]
            raise OllamaError(f"Ollama no pudo crear {name} ({response.status_code}): {detail}")

    def delete(self, name: str) -> bool:
        response = self._call("DELETE", "/api/delete", json={"model": name})
        if response.status_code == 404:
            return False
        if response.status_code >= 400:
            raise OllamaError(f"Ollama rechazó borrar {name} ({response.status_code})")
        return True
