"""Petición original → checklist verificable, con reglas deterministas (sin IA: un modelo que
extrae y aprueba sus propios requisitos se estaría validando a sí mismo).

Solo se crean los requisitos que se reconocen. Un requisito de comportamiento nunca es PASS sin
ejecución: con análisis estático queda, como mucho, PARTIAL."""

import ast
import re
from dataclasses import dataclass

from code_validation.parser import ParsedAnswer
from code_validation.python_static import STDLIB, PythonAnalysis
from code_validation.schemas import ExecutionResult, Requirement, RequirementStatus
from code_validation.tests_check import Framework, TestSummary

_IDENT = r"(`[A-Za-z_][A-Za-z0-9_]*`|[A-Za-z_][A-Za-z0-9_]*)"
_FUNCTION = re.compile(
    rf"\b(?:funci[oó]n|function|m[eé]todo|method)\s+(?:llamada\s+|named\s+|called\s+)?{_IDENT}",
    re.IGNORECASE,
)
_CLASS = re.compile(
    rf"\b(?:clase|class)\s+(?:llamada\s+|named\s+|called\s+)?{_IDENT}", re.IGNORECASE
)
_NOT_NAMES = frozenset(
    {
        "que",
        "de",
        "para",
        "con",
        "en",
        "un",
        "una",
        "the",
        "a",
        "an",
        "to",
        "that",
        "which",
        "python",
        "llamada",
        "named",
        "called",
    }
)
_AT_LEAST = re.compile(
    r"(?:al\s+menos|como\s+m[ií]nimo|m[ií]nimo(?:\s+de)?|at\s+least|minimum\s+of)\s+(\d{1,3})\s+"
    r"(?:casos|tests?|pruebas|test\s+cases|cases)",
    re.IGNORECASE,
)
_NO_EXTERNAL = re.compile(
    r"(?:sin|no\s+(?:uses?|utilic\w*|emplees?))\s+(?:usar\s+|utilizar\s+)?(?:ninguna\s+)?"
    r"(?:librer[ií]as?|bibliotecas?|dependencias?|paquetes?)\s+(?:externas?|de\s+terceros)|"
    r"(?:solo|s[oó]lo|[uú]nicamente)\s+(?:la\s+)?(?:biblioteca|librer[ií]a)\s+est[aá]ndar|"
    r"no\s+external\s+(?:libraries|dependencies|packages)|standard\s+library\s+only",
    re.IGNORECASE,
)
_RETURNS_BOOL = re.compile(
    r"(?:devuelv\w*|retorn\w*|returns?)\s+(?:un\s+|a\s+)?(?:bool(?:eano|ean)?|true\s+(?:o|or)\s+false)",
    re.IGNORECASE,
)
_TYPE_HANDLING = re.compile(
    r"(?:gestion\w*|manej\w*|control\w*|handl\w*)\s+(?:los\s+|de\s+)?(?:tipos?|types?)\s+"
    r"(?:incorrect\w*|inv[aá]lid\w*|wrong|invalid)|TypeError",
    re.IGNORECASE,
)
_SEPARATE_FILES = re.compile(
    r"(?:separ\w*|divid\w*|split)\b.{0,40}\b(?:archivos|ficheros|files)|archivos\s+separados|"
    r"separate\s+files",
    re.IGNORECASE,
)
_HOW_TO_RUN = re.compile(
    r"(?:c[oó]mo|how\s+to)\s+(?:se\s+)?(?:ejecut\w*|correr|lanzar|run)", re.IGNORECASE
)
_FILE_NAMED = re.compile(r"(?<![\w/.-])([\w][\w/-]*\.py)(?![\w/-])")
_RUN_COMMAND = re.compile(r"\b(?:python3?\s+-m\s+pytest|pytest|python3?\s+\S+\.py)\b")


@dataclass(frozen=True)
class Evidence:
    """Lo que el resto del motor ya ha comprobado; los requisitos solo lo leen."""

    parsed: ParsedAnswer
    implementation: list[PythonAnalysis]
    tests: list[PythonAnalysis]
    test_summary: TestSummary
    execution: ExecutionResult | None


def requested_framework(request: str) -> Framework | None:
    text = request.lower()
    if "pytest" in text:
        return "pytest"
    if "unittest" in text:
        return "unittest"
    return None


def expected_files(request: str) -> list[str]:
    return list(dict.fromkeys(_FILE_NAMED.findall(request)))


def _looks_like_identifier(raw: str, kind: str) -> bool:
    """Evita «función recursiva» o «clase base»: un nombre en `código`, con «_» o dígitos,
    en camelCase o, para clases, en PascalCase."""
    name = raw.strip("`")
    if name.lower() in _NOT_NAMES:
        return False
    if raw.startswith("`") or "_" in name or any(c.isdigit() for c in name):
        return True
    if kind == "class":
        return name[0].isupper()
    return name[0].islower() and any(c.isupper() for c in name[1:])


def _names(pattern: re.Pattern[str], request: str, kind: str) -> list[str]:
    found = [m.group(1) for m in pattern.finditer(request)]
    return list(dict.fromkeys(n.strip("`") for n in found if _looks_like_identifier(n, kind)))


def _defines(
    analyses: list[PythonAnalysis], name: str, kind: type[ast.AST]
) -> PythonAnalysis | None:
    for analysis in analyses:
        if analysis.tree is not None and any(
            isinstance(node, kind) and getattr(node, "name", None) == name
            for node in ast.walk(analysis.tree)
        ):
            return analysis
    return None


def _returns_bool_annotation(analysis: PythonAnalysis, name: str) -> bool:
    if analysis.tree is None:
        return False
    for node in ast.walk(analysis.tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return isinstance(node.returns, ast.Name) and node.returns.id == "bool"
    return False


def build_requirements(request: str, evidence: Evidence) -> list[Requirement]:
    requirements: list[Requirement] = []

    def add(description: str, kind: str, status: RequirementStatus, proof: str) -> None:
        requirements.append(
            Requirement(f"REQ-{len(requirements) + 1:03d}", description, kind, status, proof)  # type: ignore[arg-type]
        )

    executed_ok = evidence.execution is not None and evidence.execution.succeeded
    functions = _names(_FUNCTION, request, "function")
    for name in functions:
        where = _defines(evidence.implementation, name, ast.FunctionDef)
        add(
            f"Existe la función {name}",
            "structural",
            RequirementStatus.PASS if where else RequirementStatus.FAIL,
            f"definida en {where.file.path}" if where else "no está definida en el código",
        )
    for name in _names(_CLASS, request, "class"):
        where = _defines(evidence.implementation, name, ast.ClassDef)
        add(
            f"Existe la clase {name}",
            "structural",
            RequirementStatus.PASS if where else RequirementStatus.FAIL,
            f"definida en {where.file.path}" if where else "no está definida en el código",
        )

    for path in expected_files(request):
        present = any(f.path.endswith(path) for f in evidence.parsed.files)
        add(
            f"Existe el archivo {path}",
            "structural",
            RequirementStatus.PASS if present else RequirementStatus.FAIL,
            "presente en la respuesta" if present else "no aparece en la respuesta",
        )

    if _SEPARATE_FILES.search(request):
        ok = len(evidence.implementation) >= 1 and len(evidence.tests) >= 1
        add(
            "Código y tests en archivos separados",
            "structural",
            RequirementStatus.PASS if ok else RequirementStatus.FAIL,
            f"{len(evidence.implementation)} archivo(s) de código y {len(evidence.tests)} de tests",
        )

    if _NO_EXTERNAL.search(request):
        external = sorted(
            {m for a in evidence.implementation for m in a.imported_modules}
            - STDLIB
            - {a.file.module for a in evidence.implementation}
        )
        add(
            "No usa librerías externas",
            "dependency",
            RequirementStatus.FAIL if external else RequirementStatus.PASS,
            f"importa {', '.join(external)}" if external else "solo biblioteca estándar",
        )

    if _RETURNS_BOOL.search(request):
        target = next(
            (w for n in functions if (w := _defines(evidence.implementation, n, ast.FunctionDef))),
            None,
        )
        annotated = target is not None and any(
            _returns_bool_annotation(target, n) for n in functions
        )
        if executed_ok:
            add(
                "Devuelve un booleano",
                "behavioral",
                RequirementStatus.PASS,
                "tests ejecutados y superados en el sandbox",
            )
        else:
            add(
                "Devuelve un booleano",
                "behavioral",
                RequirementStatus.PARTIAL if annotated else RequirementStatus.UNVERIFIED,
                "anotado «-> bool»; sin ejecución" if annotated else "sin ejecución",
            )

    if _TYPE_HANDLING.search(request):
        checks_types = any(
            isinstance(node, ast.Call) and getattr(node.func, "id", "") == "isinstance"
            for a in evidence.implementation
            if a.tree is not None
            for node in ast.walk(a.tree)
        )
        status = (
            RequirementStatus.PASS
            if executed_ok and checks_types
            else RequirementStatus.PARTIAL
            if checks_types
            else RequirementStatus.UNVERIFIED
        )
        add(
            "Gestiona tipos de entrada incorrectos",
            "behavioral",
            status,
            "comprueba tipos con isinstance" + ("" if executed_ok else "; sin ejecución")
            if checks_types
            else "no se encontró comprobación de tipos",
        )

    framework = requested_framework(request)
    if framework is not None:
        frameworks = evidence.test_summary.frameworks
        if not evidence.tests:
            add(
                f"Tests con {framework}",
                "testing",
                RequirementStatus.FAIL,
                "no hay archivos de test",
            )
        else:
            ok = frameworks == {framework}
            add(
                f"Tests con {framework}",
                "testing",
                RequirementStatus.PASS if ok else RequirementStatus.FAIL,
                f"framework detectado: {', '.join(sorted(frameworks)) or 'ninguno'}",
            )

    if minimum := _AT_LEAST.search(request):
        wanted = int(minimum.group(1))
        found = evidence.test_summary.cases
        if found < wanted:
            status = (
                RequirementStatus.PARTIAL
                if not evidence.test_summary.exact
                else RequirementStatus.FAIL
            )
        else:
            status = RequirementStatus.PASS
        note = "" if evidence.test_summary.exact else " (aprox.: parametrize no literal)"
        add(f"Al menos {wanted} casos de test", "testing", status, f"{found} casos{note}")

    if _HOW_TO_RUN.search(request):
        text = evidence.parsed.prose + "\n".join(evidence.parsed.commands)
        found_command = _RUN_COMMAND.search(text)
        add(
            "Explica cómo ejecutar",
            "documentation",
            RequirementStatus.PASS if found_command else RequirementStatus.FAIL,
            f"incluye «{found_command.group(0)}»" if found_command else "no incluye el comando",
        )

    return requirements
