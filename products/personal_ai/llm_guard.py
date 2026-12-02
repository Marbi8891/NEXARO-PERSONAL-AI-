"""Guardrails deterministas para contenido generado por el proveedor de IA.

La salida del modelo es texto no confiable. Este módulo no ejecuta herramientas ni concede
permisos. Revisa bloques de código antes de devolverlos al cliente.
"""

import re
from dataclasses import dataclass

from products.personal_ai.code_security import analyze_code

MAX_MODEL_OUTPUT_CHARS = 50_000
_FENCE = re.compile(r"^\s*```([a-zA-Z0-9_+.-]*)\s*\n(.*?)\n```", re.MULTILINE | re.DOTALL)
_LANGUAGE_MAP = {
    "py": "python",
    "python": "python",
    "sh": "shell",
    "bash": "bash",
    "shell": "shell",
    "powershell": "powershell",
    "ps1": "powershell",
    "text": "text",
}


@dataclass(frozen=True)
class OutputInspection:
    allowed: bool
    reason: str | None = None
    rule_id: str | None = None


def inspect_model_output(output: str) -> OutputInspection:
    """Bloquea respuestas excesivas y bloques con comandos destructivos ejecutables.

    No interpreta la prosa como órdenes ni intenta decidir si una respuesta es verdadera.
    Los ejemplos de comandos en texto normal no se ejecutan y no se bloquean por sí solos.
    """
    if len(output) > MAX_MODEL_OUTPUT_CHARS:
        return OutputInspection(
            False, "La respuesta supera el límite de salida.", "OUTPUT-LIMIT-001"
        )

    for match in _FENCE.finditer(output):
        language = _LANGUAGE_MAP.get(match.group(1).lower())
        if language is None:
            continue
        try:
            result = analyze_code(match.group(2), language)
        except ValueError:
            continue
        finding = next(
            (
                item for item in result["findings"]
                if item["rule_id"] == "COMMAND-DESTRUCTIVE-001"
                and item["severity"] == "critical"
            ),
            None,
        )
        if finding is not None:
            return OutputInspection(
                False,
                "La respuesta contiene un bloque de código con un comando destructivo.",
                "OUTPUT-DESTRUCTIVE-001",
            )
    return OutputInspection(True)
