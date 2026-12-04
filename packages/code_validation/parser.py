"""Respuesta del modelo → archivos. Acepta el formato estructurado (`{"files": [...]}`) y Markdown
con bloques de código; el nombre del archivo sale de la línea anterior al bloque o de un
comentario en su primera línea. Un bloque sin nombre recibe `snippet_N.py`."""

import contextlib
import json
import re
from dataclasses import dataclass, field

from code_validation.schemas import SourceFile

_FENCE = re.compile(r"```([A-Za-z0-9_+-]*)[^\n]*\n(.*?)```", re.DOTALL)
_FILENAME = r"[\w][\w./-]*\.(?:py|txt|toml|cfg|ini|md|json|ya?ml|sh|ps1|js|ts|html|css|sql)"
_NAME_BEFORE = re.compile(rf"(?<![\w/.-])({_FILENAME})(?![\w/.-])")
_NAME_IN_COMMENT = re.compile(
    rf"^\s*(?:#|//|--)\s*(?:(?:archivo|fichero|file(?:name)?)\s*:\s*)?({_FILENAME})\s*$",
    re.IGNORECASE,
)
_LANGUAGES = {
    "python": "python",
    "py": "python",
    "python3": "python",
    "pytest": "python",
    "bash": "shell",
    "sh": "shell",
    "shell": "shell",
    "console": "shell",
    "zsh": "shell",
    "powershell": "shell",
    "ps1": "shell",
    "pwsh": "shell",
    "cmd": "shell",
}
_EXTENSIONS = {".py": "python", ".sh": "shell", ".ps1": "shell"}
_PYTHON_HINT = re.compile(r"^\s*(def |class |import |from \w[\w.]* import )", re.MULTILINE)


@dataclass
class ParsedAnswer:
    files: list[SourceFile] = field(default_factory=list)  # archivos de código (sin comandos)
    commands: list[str] = field(default_factory=list)  # bloques de terminal (cómo ejecutar)
    prose: str = ""  # texto fuera de los bloques de código
    unclosed_fence: bool = False  # un ``` abierto que no se cierra: respuesta cortada
    structured: bool = False  # llegó como {"files": [...]}


def _language(tag: str, path: str | None, code: str) -> str:
    if tag.lower() in _LANGUAGES:
        return _LANGUAGES[tag.lower()]
    if path is not None:
        for ext, language in _EXTENSIONS.items():
            if path.endswith(ext):
                return language
        return "text"
    if tag:
        return tag.lower()
    return "python" if _PYTHON_HINT.search(code) else "text"


def _name_before(text: str) -> str | None:
    """Nombre de archivo en la última línea con texto antes del bloque («**app.py**:»)."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    found = _NAME_BEFORE.findall(lines[-1])
    return found[-1] if found else None


def _structured(answer: str) -> list[SourceFile] | None:
    text = answer.strip()
    if not text.startswith("{"):
        return None
    with contextlib.suppress(ValueError):
        data = json.loads(text)
        items = data.get("files") if isinstance(data, dict) else None
        if isinstance(items, list) and all(
            isinstance(i, dict)
            and isinstance(i.get("path"), str)
            and isinstance(i.get("content"), str)
            for i in items
        ):
            return [
                SourceFile(i["path"], i["content"], _language("", i["path"], "")) for i in items
            ]
    return None


def parse_answer(answer: str) -> ParsedAnswer:
    structured = _structured(answer)
    if structured is not None:
        return ParsedAnswer(files=structured, structured=True)

    parsed = ParsedAnswer()
    by_path: dict[str, SourceFile] = {}  # un archivo repetido: gana la última versión
    prose: list[str] = []
    position = 0
    snippet = 0
    for match in _FENCE.finditer(answer):
        before = answer[position : match.start()]
        prose.append(before)
        position = match.end()
        tag, code = match.group(1), match.group(2)
        lines = code.splitlines()
        path = None
        if lines and (first := _NAME_IN_COMMENT.match(lines[0])):
            path = first.group(1)
        path = path or _name_before(before)
        language = _language(tag, path, code)
        if language == "shell":
            parsed.commands.append(code)
            continue
        if path is None:
            if language != "python":
                continue  # salida de ejemplo, texto: no es un archivo del proyecto
            snippet += 1
            path = f"snippet_{snippet}.py"
        by_path[path] = SourceFile(path, code, language)
    rest = answer[position:]
    # Lo que queda tras el último bloque cerrado: si abre otro, la respuesta se cortó dentro.
    parsed.unclosed_fence = "```" in rest
    prose.append(rest.split("```", 1)[0])
    parsed.prose = "".join(prose)
    parsed.files = list(by_path.values())
    return parsed
