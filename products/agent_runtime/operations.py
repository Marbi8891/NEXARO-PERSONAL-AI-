"""Operaciones ejecutables (APEX M3): el cliente elige una operación tipada y el servidor decide
el ``argv``. Nunca se acepta un comando libre. La aprobación (M2) se pide con ``tool = TOOL`` y
exactamente la misma ``operation`` y los mismos ``params``.
"""

from __future__ import annotations

from typing import Any

from products.agent_runtime.workspaces import WorkspacePathError, split_path

TOOL = "python"
OPERATIONS = ("python.run", "python.unittest")
MAX_ARGS = 16
MAX_ARG_CHARS = 256


class OperationError(ValueError):
    """Operación o parámetros no válidos (mensaje apto para el usuario)."""


def build_argv(operation: str, params: dict[str, Any]) -> list[str]:
    if operation == "python.run":
        return _python_run(params)
    if operation == "python.unittest":
        if params:
            raise OperationError("python.unittest no admite parámetros")
        # Descubre test*.py en el workspace; solo biblioteca estándar.
        return ["python3", "-m", "unittest"]
    raise OperationError("Operación no soportada")


def _python_run(params: dict[str, Any]) -> list[str]:
    if not set(params) <= {"path", "args"} or "path" not in params:
        raise OperationError("python.run admite solo 'path' y 'args'")
    path = params["path"]
    if not isinstance(path, str):
        raise OperationError("'path' debe ser texto")
    try:
        parts = split_path(path)
    except WorkspacePathError:
        raise OperationError("Ruta no permitida") from None
    if not parts or not parts[-1].endswith(".py"):
        raise OperationError("'path' debe ser un archivo .py del workspace")
    args = params.get("args", [])
    if (
        not isinstance(args, list)
        or len(args) > MAX_ARGS
        or not all(isinstance(a, str) and len(a) <= MAX_ARG_CHARS and "\x00" not in a for a in args)
    ):
        raise OperationError(f"'args': hasta {MAX_ARGS} textos de {MAX_ARG_CHARS} caracteres")
    # "./" evita que un nombre como "-c.py" se interprete como opción del intérprete.
    return ["python3", "./" + "/".join(parts), *args]
