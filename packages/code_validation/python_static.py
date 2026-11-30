"""Análisis estático de Python sin ejecutar nada: sintaxis (`compile`, que no ejecuta),
imports, nombres sin definir, cuerpos vacíos y expresiones regulares.

Las regex solo se COMPILAN aquí (coste lineal en el tamaño del patrón). Probarlas contra textos
puede colgar el proceso con un patrón catastrófico: eso se hace en el sandbox (Fase 3).
"""

import ast
import builtins
import re
import sys
from dataclasses import dataclass, field

from code_validation.schemas import Issue, SourceFile

STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}
_BUILTINS = frozenset(dir(builtins)) | {
    "__name__",
    "__file__",
    "__doc__",
    "__builtins__",
    "__spec__",
    "__loader__",
    "__package__",
}
_RE_FUNCS = frozenset(
    {"compile", "match", "fullmatch", "search", "findall", "finditer", "sub", "subn", "split"}
)
_FLAGS_POSITION = {
    "compile": 1,
    "match": 2,
    "fullmatch": 2,
    "search": 2,
    "findall": 2,
    "finditer": 2,
    "split": 3,
    "sub": 4,
    "subn": 4,
}
_VALIDATING = frozenset({"compile", "match", "fullmatch"})
# Grupo repetido cuyo cuerpo es un único átomo repetido (más átomos opcionales): «(a+)+»,
# «(.*)*», «(\w+\s?)+». La misma cadena se puede partir de muchas formas: backtracking
# exponencial. «(\.[a-z]+)*» no cuenta: el literal obligatorio fija dónde empieza cada vuelta.
_ATOM = r"(?:\[[^\]]*\]|\\.|[^()\\\[|])"
_NESTED_QUANTIFIER = re.compile(rf"\((?:\?:)?{_ATOM}[+*](?:{_ATOM}[?*])*\)[+*{{]")
_EXEMPT_DECORATORS = frozenset({"abstractmethod", "overload", "abstractproperty"})
_EXEMPT_BASES = frozenset({"Protocol", "ABC"})


@dataclass
class PythonAnalysis:
    file: SourceFile
    tree: ast.Module | None  # None: no compila
    issues: list[Issue] = field(default_factory=list)
    imported_modules: set[str] = field(default_factory=set)  # módulos de primer nivel
    top_level: set[str] = field(default_factory=set)  # funciones, clases y variables del módulo


def _issue(
    file: SourceFile, kind: str, message: str, line: int | None, warning: bool = False
) -> Issue:
    return Issue(kind, message, "warning" if warning else "error", file.path, line)


def _syntax(file: SourceFile) -> tuple[ast.Module | None, Issue | None]:
    try:
        # compile() detecta también lo que ast.parse acepta y el compilador no («return» fuera
        # de una función). No ejecuta el código.
        compile(file.content, file.path, "exec", dont_inherit=True)
        return ast.parse(file.content, file.path), None
    except SyntaxError as exc:
        kind = "indentation_error" if isinstance(exc, IndentationError) else "syntax_error"
        return None, _issue(file, kind, f"{type(exc).__name__}: {exc.msg}", exc.lineno)
    except ValueError as exc:  # bytes nulos
        return None, _issue(file, "syntax_error", f"Código no válido: {exc}", None)


def _decorator_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Attribute):
        return target.attr
    return target.id if isinstance(target, ast.Name) else ""


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else ""


def _placeholders(file: SourceFile, tree: ast.Module) -> list[Issue]:
    """Funciones sin implementación («...» o «pass»), salvo las abstractas, sobrecargas y
    las de un Protocol/ABC, donde un cuerpo vacío es lo correcto."""
    exempt: set[int] = set()
    for cls in ast.walk(tree):
        if isinstance(cls, ast.ClassDef) and any(_base_name(b) in _EXEMPT_BASES for b in cls.bases):
            exempt.update(id(n) for n in cls.body)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or id(node) in exempt:
            continue
        if any(_decorator_name(d) in _EXEMPT_DECORATORS for d in node.decorator_list):
            continue
        body = node.body
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            body = body[1:]  # docstring
        empty = not body or (
            len(body) == 1
            and (
                isinstance(body[0], ast.Pass)
                or (
                    isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and body[0].value.value is Ellipsis
                )
            )
        )
        if empty:
            found.append(
                _issue(
                    file,
                    "placeholder",
                    f"La función «{node.name}» no tiene implementación",
                    node.lineno,
                )
            )
    return found


def _flags(node: ast.expr | None, re_names: set[str]) -> int:
    """Valor de `flags` si es literal («re.I | re.M», un entero); 0 si no se puede saber."""
    if node is None:
        return 0
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _flags(node.left, re_names) | _flags(node.right, re_names)
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in re_names
        and isinstance(getattr(re, node.attr, None), re.RegexFlag)
    ):
        return int(getattr(re, node.attr))
    return 0


def _regex_issues(file: SourceFile, tree: ast.Module) -> list[Issue]:
    re_names: set[str] = set()  # «import re», «import re as regex»
    re_funcs: dict[str, str] = {}  # «from re import compile as c» → {"c": "compile"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            re_names.update(a.asname or a.name for a in node.names if a.name == "re")
        elif isinstance(node, ast.ImportFrom) and node.module == "re" and node.level == 0:
            re_funcs.update({a.asname or a.name: a.name for a in node.names if a.name in _RE_FUNCS})
    found: list[Issue] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in re_names
            and func.attr in _RE_FUNCS
        ):
            name = func.attr
        elif isinstance(func, ast.Name) and func.id in re_funcs:
            name = re_funcs[func.id]
        else:
            continue
        keywords = {k.arg: k.value for k in node.keywords if k.arg}
        pattern_node = node.args[0] if node.args else keywords.get("pattern")
        if not isinstance(pattern_node, ast.Constant) or not isinstance(
            pattern_node.value, (str, bytes)
        ):
            continue  # patrón construido en ejecución: solo se puede probar en el sandbox
        position = _FLAGS_POSITION[name]
        flags_node = node.args[position] if len(node.args) > position else keywords.get("flags")
        pattern = pattern_node.value
        try:
            compiled = re.compile(pattern, _flags(flags_node, re_names))
        except re.error as exc:
            found.append(
                _issue(
                    file,
                    "regex_error",
                    f"Expresión regular inválida ({exc.msg}, posición {exc.pos}): {pattern!r}",
                    node.lineno,
                )
            )
            continue
        empty = b"" if isinstance(pattern, bytes) else ""
        if name in _VALIDATING and compiled.fullmatch(empty) is not None:  # type: ignore[arg-type]
            found.append(
                _issue(
                    file,
                    "regex_too_permissive",
                    f"La expresión regular {pattern!r} acepta una cadena vacía",
                    node.lineno,
                    warning=True,
                )
            )
        if isinstance(pattern, str) and _NESTED_QUANTIFIER.search(pattern):
            found.append(
                _issue(
                    file,
                    "regex_redos_risk",
                    f"Cuantificadores anidados en {pattern!r}: riesgo de backtracking "
                    "catastrófico (ReDoS)",
                    node.lineno,
                    warning=True,
                )
            )
    return found


def analyze(
    file: SourceFile, local_modules: set[str], available: frozenset[str] = frozenset()
) -> PythonAnalysis:
    """`local_modules`: otros archivos de la misma respuesta (se pueden importar entre sí).
    `available`: módulos de terceros instalados en el sandbox (p. ej. pytest)."""
    tree, syntax = _syntax(file)
    analysis = PythonAnalysis(file, tree)
    if tree is None:
        analysis.issues.append(syntax)  # type: ignore[arg-type]
        return analysis

    defined: set[str] = set()
    bound_imports: dict[str, int] = {}  # nombre importado → línea
    star_import = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                analysis.imported_modules.add(top)
                bound_imports[alias.asname or top] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                analysis.imported_modules.add(node.module.split(".")[0])
            for alias in node.names:
                if alias.name == "*":
                    star_import = True
                elif node.module != "__future__":
                    bound_imports[alias.asname or alias.name] = node.lineno
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defined.add(node.name)
        elif isinstance(node, ast.arg):
            defined.add(node.arg)
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            defined.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            defined.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            defined.update(node.names)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            defined.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            defined.add(node.rest)
    defined.update(bound_imports)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            analysis.top_level.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            analysis.top_level.update(t.id for t in targets if isinstance(t, ast.Name))
    analysis.top_level.update(bound_imports)  # lo importado también se puede reimportar

    for module in sorted(analysis.imported_modules):
        if module not in STDLIB and module not in local_modules and module not in available:
            analysis.issues.append(
                _issue(
                    file,
                    "missing_dependency",
                    f"«{module}» no es de la biblioteca estándar, no es un archivo de la "
                    "respuesta y no está disponible en el entorno de ejecución",
                    None,
                )
            )

    used: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.setdefault(node.id, node.lineno)
    exported: set[str] = set()
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets)
            and isinstance(node.value, (ast.List, ast.Tuple))
        ):
            exported.update(
                e.value
                for e in node.value.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)
            )

    if not star_import:  # con «import *» no se sabe qué nombres existen
        for name, line in sorted(used.items(), key=lambda item: item[1]):
            if name in defined or name in _BUILTINS:
                continue
            if name in STDLIB or name in available:
                analysis.issues.append(
                    _issue(
                        file, "missing_import", f"Se usa «{name}» sin importarlo (NameError)", line
                    )
                )
            else:
                analysis.issues.append(
                    _issue(file, "undefined_name", f"«{name}» no está definido (NameError)", line)
                )

    if not file.path.endswith("__init__.py"):
        for name, line in bound_imports.items():
            if name not in used and name not in exported:
                analysis.issues.append(
                    _issue(file, "unused_import", f"Import sin usar: «{name}»", line, warning=True)
                )

    analysis.issues.extend(_placeholders(file, tree))
    analysis.issues.extend(_regex_issues(file, tree))
    return analysis
