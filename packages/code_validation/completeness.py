"""¿La respuesta está entera? Corte por longitud, bloques sin cerrar, archivos pedidos que
faltan o vacíos y marcadores de omisión («# resto del código...», «añade aquí»)."""

import re

from code_validation.parser import ParsedAnswer
from code_validation.schemas import Issue

_OMISSION = re.compile(
    r"(?:#|//|--)\s*(?:\.\.\.|…|(?:el\s+)?resto\s+del?\s+c[oó]digo|añade\s+aqu[ií]|"
    r"tu\s+c[oó]digo\s+aqu[ií]|implementa(?:r|ción)?\s+aqu[ií]|your\s+code\s+here|"
    r"rest\s+of\s+(?:the\s+)?code|(?:same|igual)\s+(?:as|que)\s+(?:before|antes)|"
    r"TODO\b|FIXME\b|etc\.?\s*$)",
    re.IGNORECASE,
)
_BAD_ENDING = re.compile(
    r"(?:contin[uú]a\s*(?:\.{2,}|…)|\.{3}|…|resto\s+del\s+c[oó]digo.*|añade\s+aqu[ií].*)\s*$",
    re.IGNORECASE,
)
_ETC_ENDING = re.compile(r"\betc\.?\s*$", re.IGNORECASE)


def _basename(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def check_completeness(
    answer: str,
    parsed: ParsedAnswer,
    *,
    truncated: bool = False,
    expected_files: list[str] | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    if truncated:
        issues.append(
            Issue("truncated_output", "El modelo cortó la respuesta por el límite de longitud")
        )
    if parsed.unclosed_fence:
        issues.append(
            Issue(
                "unclosed_code_block", "Hay un bloque de código sin cerrar: la respuesta se cortó"
            )
        )
    present = {_basename(f.path) for f in parsed.files}
    for expected in expected_files or []:
        if _basename(expected) not in present:
            issues.append(
                Issue("missing_file", f"Falta el archivo pedido «{expected}»", file=expected)
            )
    for file in parsed.files:
        if not file.content.strip():
            issues.append(Issue("empty_file", "El archivo está vacío", file=file.path))
            continue
        for number, line in enumerate(file.content.splitlines(), start=1):
            if _OMISSION.search(line):
                issues.append(
                    Issue(
                        "omission_marker",
                        f"Marcador de código omitido: «{line.strip()[:80]}»",
                        file=file.path,
                        line=number,
                    )
                )
    last = next((ln.strip() for ln in reversed(answer.splitlines()) if ln.strip()), "")
    if last and not last.startswith("```"):
        if _BAD_ENDING.search(last):
            issues.append(
                Issue("incomplete_ending", f"La respuesta termina sin acabar: «{last[-80:]}»")
            )
        elif _ETC_ENDING.search(last):
            issues.append(
                Issue(
                    "incomplete_ending",
                    f"La respuesta termina con «etc.»: «{last[-80:]}»",
                    "warning",
                )
            )
    return issues
