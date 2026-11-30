"""CSRF en todas las rutas (ADR-0040), no solo en las que se acordaron probar.

Dos capas, y cada una se comprueba por separado:
1. Cada ruta que cambia estado llama a `validate_origin` (directamente o por su dependencia).
2. Un filtro global rechaza con 403, antes de la ruta, cualquier POST/PUT/PATCH/DELETE en /api/
   sin un Origin permitido, aunque lleve una sesión válida.
/api/v1 queda fuera: se autentica con clave de API (Bearer), no con cookies.
"""

import inspect
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import HEADERS
from tests.integration.test_api_keys import make_key
from tests.security.test_conversation_isolation import _flatten_routes

pytestmark = pytest.mark.security

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _unsafe_routes(app: Any) -> Iterator[tuple[str, str, Any]]:
    for path, route in _flatten_routes(app.routes):
        for method in sorted((getattr(route, "methods", None) or set()) & UNSAFE):
            yield method, path, route


def _dependency_calls(dependant: Any) -> Iterator[Callable[..., Any]]:
    for sub in dependant.dependencies:
        yield sub.call
        yield from _dependency_calls(sub)


def _reaches(function: Any, name: str, seen: set[Any] | None = None) -> bool:
    """¿El código de `function` llama a `name`, directamente o a través de funciones propias?"""
    seen = seen if seen is not None else set()
    if function in seen or not (inspect.isfunction(function) or inspect.ismethod(function)):
        return False
    seen.add(function)
    try:
        source = inspect.getsource(function)
    except (OSError, TypeError):
        return False
    if re.search(rf"\b{name}\(", source):
        return True
    module = inspect.getmodule(function)
    for called in re.findall(r"\b([A-Za-z_]\w*)\(", source):
        candidate = getattr(module, called, None)
        if candidate is not None and _reaches(candidate, name, seen):
            return True
    return False


def test_every_state_changing_route_validates_the_origin_itself(app: Any) -> None:
    missing = []
    for method, path, route in _unsafe_routes(app):
        if path.startswith("/api/v1/"):
            continue
        functions = [route.endpoint, *_dependency_calls(route.dependant)]
        if not any(_reaches(f, "validate_origin") for f in functions):
            missing.append(f"{method} {path}")
    # Única excepción revisada: renderizar una plantilla no cambia nada (solo devuelve texto).
    assert missing == ["POST /api/organizations/{organization_id}/prompts/{prompt_id}/render"]


@pytest.mark.parametrize("origin", [None, "https://evil.example", "null"])
def test_global_filter_rejects_unsafe_requests_without_allowed_origin(
    app: Any, logged_in: Callable[..., TestClient], origin: str | None
) -> None:
    alice = logged_in("alice@example.com")  # sesión válida: la cookie viaja
    headers = {"Origin": origin} if origin else {}
    checked = 0
    for method, path, _route in _unsafe_routes(app):
        if path.startswith("/api/v1/"):
            continue
        url = re.sub(r"\{[^}]+\}", "x", path)
        response = alice.request(method, url, headers=headers, json={})
        assert response.status_code == 403, (method, path, response.status_code)
        assert response.headers.get("x-content-type-options") == "nosniff"
        checked += 1
    assert checked > 50  # se recorren de verdad todas las rutas


def test_allowed_origin_and_api_keys_still_work(
    logged_in: Callable[..., TestClient], client: TestClient
) -> None:
    admin = logged_in("owner@example.com", role="admin")
    assert admin.post("/api/chat", json={"message": "hola"}, headers=HEADERS).status_code == 200
    org = admin.post("/api/organizations", json={"name": "Acme", "slug": "acme"}, headers=HEADERS)
    key = make_key(admin, str(org.json()["id"]))
    secret = key["secret"]
    response = client.post(
        "/api/v1/chat",
        json={"message": "hola"},
        headers={"Authorization": f"Bearer {secret}"},  # sin Origin, como un script
    )
    assert response.status_code == 200
