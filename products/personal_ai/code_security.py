"""Análisis estático y no ejecutable de fragmentos de código para NEXARO.

Este módulo nunca ejecuta, importa ni evalúa el código recibido. Sus resultados son señales
deterministas para revisión; no constituyen una certificación de que el código sea seguro.
"""

import ast
import base64
import binascii
import re
from typing import Any

MAX_SOURCE_CHARS = 20_000
MAX_DECODED_BYTES = 4_096

_SEVERITY = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
_DESTRUCTIVE = re.compile(
    r"(?:\brm\s+-rf\s+/(?:\s|$)|\brm\s+-rf\s+--no-preserve-root\b|"
    r"\bdel\s+/s\s+/q\s+[a-z]:\\|\bformat\s+[a-z]:|"
    r"\bremove-item\b.*\b-recurse\b.*\-force)",
    re.IGNORECASE,
)
_BASE64 = re.compile(r"^[A-Za-z0-9+/]{12,}={0,2}$")


def _finding(
    rule_id: str, severity: str, title: str, detail: str, line: int | None = None
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "rule_id": rule_id,
        "severity": severity,
        "title": title,
        "detail": detail,
    }
    if line is not None:
        result["line"] = line
    return result


def _decode_base64_literals(tree: ast.AST) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    decoded: list[dict[str, str]] = []
    findings: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        value = node.value
        if len(value) > MAX_DECODED_BYTES * 2 or not _BASE64.fullmatch(value):
            continue
        try:
            raw = base64.b64decode(value, validate=True)
            if not raw or len(raw) > MAX_DECODED_BYTES:
                continue
            text = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if not text.isprintable():
            continue
        decoded.append({"value": text[:200], "encoding": "base64"})
        if _DESTRUCTIVE.search(text):
            findings.append(
                _finding(
                    "PAYLOAD-001",
                    "high",
                    "Contenido destructivo codificado",
                    "Una cadena Base64 contiene un comando de borrado o formateo.",
                    getattr(node, "lineno", None),
                )
            )
    return decoded, findings


def _python_analysis(source: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    findings: list[dict[str, Any]] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [
            _finding(
                "PYTHON-001",
                "low",
                "Código Python no parseable",
                "No se pudo construir el AST; el análisis semántico queda incompleto.",
                exc.lineno,
            )
        ], []

    decoded, payload_findings = _decode_base64_literals(tree)
    findings.extend(payload_findings)
    calls: list[tuple[str, ast.Call]] = []
    destructive_literals: list[ast.Constant] = []

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _DESTRUCTIVE.search(node.value)
        ):
            destructive_literals.append(node)
        if not isinstance(node, ast.Call):
            continue
        name = ""
        if isinstance(node.func, ast.Name):
            name = node.func.id
        elif isinstance(node.func, ast.Attribute):
            parts: list[str] = []
            current: ast.AST = node.func
            while isinstance(current, ast.Attribute):
                parts.append(current.attr)
                current = current.value
            if isinstance(current, ast.Name):
                parts.append(current.id)
            name = ".".join(reversed(parts))
        calls.append((name, node))

    sinks = {
        name
        for name, _ in calls
        if name
        in {
            "os.system",
            "os.popen",
            "subprocess.run",
            "subprocess.Popen",
            "subprocess.call",
            "subprocess.check_call",
            "subprocess.check_output",
            "exec",
            "eval",
        }
    }
    dangerous_variables: set[str] = set()
    for item in ast.walk(tree):
        if isinstance(item, ast.Assign) and any(
            isinstance(child, ast.Constant)
            and isinstance(child.value, str)
            and _DESTRUCTIVE.search(child.value)
            for child in ast.walk(item.value)
        ):
            dangerous_variables.update(
                target.id for target in item.targets if isinstance(target, ast.Name)
            )

    def passes_destructive_command(call: ast.Call) -> bool:
        values = [
            child.value
            for argument in [*call.args, *(keyword.value for keyword in call.keywords)]
            for child in ast.walk(argument)
            if isinstance(child, ast.Constant) and isinstance(child.value, str)
        ]
        joined = " ".join(values)
        names = {
            child.id
            for argument in [*call.args, *(keyword.value for keyword in call.keywords)]
            for child in ast.walk(argument)
            if isinstance(child, ast.Name)
        }
        return bool(_DESTRUCTIVE.search(joined)) or bool(names & dangerous_variables)

    executed_destructive = any(
        name in sinks and passes_destructive_command(node) for name, node in calls
    )
    for name, node in calls:
        line = getattr(node, "lineno", None)
        if name in {"exec", "eval"}:
            severity = "critical" if name == "exec" else "high"
            findings.append(
                _finding(
                    "PYTHON-EXEC-001",
                    severity,
                    "Ejecución dinámica de código",
                    f"La llamada {name} ejecuta o evalúa contenido dinámico.",
                    line,
                )
            )
        elif name in {"os.system", "os.popen"} or name.startswith("subprocess."):
            findings.append(
                _finding(
                    "PYTHON-PROC-001",
                    "high" if name in {"os.system", "os.popen"} else "medium",
                    "Lanzamiento de procesos del sistema",
                    f"La llamada {name} puede ejecutar comandos o programas externos.",
                    line,
                )
            )
        elif name in {"pickle.loads", "marshal.loads", "yaml.load"}:
            findings.append(
                _finding(
                    "PYTHON-DESERIALIZE-001",
                    "high",
                    "Deserialización potencialmente insegura",
                    f"La llamada {name} requiere revisar la procedencia y el formato de los datos.",
                    line,
                )
            )

    if executed_destructive and not destructive_literals:
        call = next(
            node for name, node in calls if name in sinks and passes_destructive_command(node)
        )
        findings.append(
            _finding(
                "COMMAND-DESTRUCTIVE-001",
                "critical",
                "Comando destructivo detectado",
                "Los argumentos de una llamada de ejecución contienen un comando destructivo.",
                getattr(call, "lineno", None),
            )
        )

    if destructive_literals:
        executed = executed_destructive
        node = destructive_literals[0]
        findings.append(
            _finding(
                "COMMAND-DESTRUCTIVE-001",
                "critical" if executed else "medium",
                "Comando destructivo detectado",
                (
                    "El comando destructivo aparece junto a una llamada de ejecución; bloquear "
                    "cualquier intento de ejecutarlo."
                    if executed
                    else "El comando aparece como texto. En este fragmento no se demuestra que "
                    "se ejecute."
                ),
                getattr(node, "lineno", None),
            )
        )
    return findings, decoded


def _shell_analysis(source: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for number, line in enumerate(source.splitlines(), 1):
        if _DESTRUCTIVE.search(line):
            findings.append(
                _finding(
                    "COMMAND-DESTRUCTIVE-001",
                    "critical",
                    "Comando destructivo detectado",
                    "La línea contiene un comando de borrado o formateo de alto impacto.",
                    number,
                )
            )
    return findings


def analyze_code(source: str, language: str = "python") -> dict[str, Any]:
    """Devuelve señales de riesgo sin ejecutar el contenido recibido."""
    if len(source) > MAX_SOURCE_CHARS:
        raise ValueError(f"El código supera el límite de {MAX_SOURCE_CHARS} caracteres")
    normalized = language.strip().lower()
    if normalized not in {"python", "shell", "bash", "powershell", "text"}:
        raise ValueError("Lenguaje no admitido para análisis estático")

    decoded: list[dict[str, str]] = []
    if normalized == "python":
        findings, decoded = _python_analysis(source)
    elif normalized in {"shell", "bash", "powershell"}:
        findings = _shell_analysis(source)
    else:
        findings = _shell_analysis(source)

    # Deduplicación estable: misma regla y línea no se repiten.
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, int | None]] = set()
    for item in findings:
        key = (str(item["rule_id"]), item.get("line"))
        if key not in seen:
            seen.add(key)
            unique.append(item)

    risk = max(
        (str(item["severity"]) for item in unique),
        key=lambda severity: _SEVERITY[severity],
        default="none",
    )
    decision = (
        "block_execution"
        if risk in {"critical", "high"}
        else "manual_review"
        if risk in {"medium", "low"}
        else "no_known_indicators"
    )
    return {
        "language": normalized,
        "risk_level": risk,
        "decision": decision,
        "findings": unique,
        "decoded_payloads": decoded,
        "execution_performed": False,
        "execution_authorized": False,
        "limitations": [
            "Análisis estático heurístico; puede producir falsos positivos y falsos negativos.",
            "La ausencia de hallazgos no demuestra que el código sea seguro.",
            "Este analizador no ejecuta ni autoriza la ejecución del código.",
        ],
    }
