"""Tests generados: framework, mezcla pytest/unittest, número de casos, aserciones y
correspondencia con la implementación. Un test no es válido solo porque el modelo lo escribió."""

import ast
from dataclasses import dataclass, field
from typing import Literal

from code_validation.python_static import PythonAnalysis
from code_validation.schemas import Issue

Framework = Literal["pytest", "unittest"]


@dataclass
class TestSummary:
    frameworks: set[Framework] = field(default_factory=set)
    cases: int = 0  # incluye cada combinación de @pytest.mark.parametrize
    exact: bool = True  # False si algún parametrize no es literal (se cuenta como 1)
    issues: list[Issue] = field(default_factory=list)


def _is_testcase(cls: ast.ClassDef) -> bool:
    return any(
        (isinstance(b, ast.Attribute) and b.attr == "TestCase")
        or (isinstance(b, ast.Name) and b.id == "TestCase")
        for b in cls.bases
    )


def _parametrize_cases(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[int, bool, bool]:
    """(casos, exacto, usa parametrize). Varios parametrize se multiplican, como en pytest."""
    total, exact, used = 1, True, False
    for deco in fn.decorator_list:
        if (
            isinstance(deco, ast.Call)
            and isinstance(deco.func, ast.Attribute)
            and deco.func.attr == "parametrize"
        ):
            used = True
            values = deco.args[1] if len(deco.args) > 1 else None
            values = values or next((k.value for k in deco.keywords if k.arg == "argvalues"), None)
            if isinstance(values, (ast.List, ast.Tuple)):
                total *= max(len(values.elts), 1)
            else:
                exact = False
    return total, exact, used


def _asserts(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            target = node.func
            name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
            if name.startswith("assert") or name in {"raises", "warns", "fail", "approx"}:
                return True
        if isinstance(node, ast.With):
            for item in node.items:
                call = item.context_expr
                if (
                    isinstance(call, ast.Call)
                    and isinstance(call.func, ast.Attribute)
                    and (call.func.attr in {"raises", "assertRaises", "warns", "assertRaisesRegex"})
                ):
                    return True
    return False


def check_tests(
    tests: list[PythonAnalysis],
    implementation: list[PythonAnalysis],
    requested: Framework | None = None,
) -> TestSummary:
    summary = TestSummary()
    provided = {a.file.module: a.top_level for a in implementation if a.tree is not None}
    for analysis in tests:
        if analysis.tree is None:
            continue  # el error de sintaxis ya está registrado
        tree, path = analysis.tree, analysis.file.path
        # «unittest» importado no basta: `from unittest.mock import patch` es normal con pytest.
        # Cuenta como unittest una clase TestCase (abajo).
        if "pytest" in analysis.imported_modules:
            summary.frameworks.add("pytest")

        functions: list[tuple[ast.FunctionDef | ast.AsyncFunctionDef, bool]] = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
                "test"
            ):
                functions.append((node, False))
            elif isinstance(node, ast.ClassDef):
                testcase = _is_testcase(node)
                if testcase:
                    summary.frameworks.add("unittest")
                elif not node.name.startswith("Test"):
                    continue
                functions.extend(
                    (m, testcase)
                    for m in node.body
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and m.name.startswith("test")
                )
        if any(not testcase for _, testcase in functions):
            summary.frameworks.add("pytest")  # funciones o clases Test* sueltas: estilo pytest

        for fn, testcase in functions:
            cases, exact, parametrized = _parametrize_cases(fn)
            if testcase and parametrized:
                summary.issues.append(
                    Issue(
                        "test_framework_mismatch",
                        f"«{fn.name}» usa @pytest.mark.parametrize dentro de unittest.TestCase: "
                        "pytest no lo admite en esas clases",
                        "error",
                        path,
                        fn.lineno,
                    )
                )
            elif testcase and len(fn.args.args) > 1:
                summary.issues.append(
                    Issue(
                        "test_framework_mismatch",
                        f"«{fn.name}» pide fixtures de pytest en un unittest.TestCase",
                        "error",
                        path,
                        fn.lineno,
                    )
                )
            if not _asserts(fn):
                summary.issues.append(
                    Issue(
                        "test_without_assertions",
                        f"«{fn.name}» no comprueba nada",
                        "warning",
                        path,
                        fn.lineno,
                    )
                )
            summary.cases += cases
            summary.exact = summary.exact and exact

        for item in ast.walk(tree):
            if not isinstance(item, ast.ImportFrom) or item.level != 0 or not item.module:
                continue
            module = item.module.split(".")[0]
            if module not in provided:
                continue
            for alias in item.names:
                if alias.name != "*" and alias.name not in provided[module]:
                    summary.issues.append(
                        Issue(
                            "test_implementation_mismatch",
                            f"El test importa «{alias.name}» de «{module}», que no lo define",
                            "error",
                            path,
                            node.lineno,
                        )
                    )

    if tests and summary.cases == 0:
        summary.issues.append(Issue("no_tests", "Hay archivos de test sin ningún caso", "error"))
    if requested is not None and summary.frameworks and requested not in summary.frameworks:
        found = " y ".join(sorted(summary.frameworks))
        summary.issues.append(
            Issue("test_framework_mismatch", f"Se pidió {requested} y se generó {found}", "error")
        )
    elif requested == "pytest" and "unittest" in summary.frameworks:
        summary.issues.append(
            Issue(
                "test_framework_mismatch",
                "Se pidió pytest y los tests mezclan pytest con unittest.TestCase",
                "error",
            )
        )
    return summary
