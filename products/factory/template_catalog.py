"""Catálogo inmutable de plantillas de Project Factory (ADR-0042).

Las plantillas son datos declarativos: no incluyen scripts, comandos ni hooks ejecutables.
Una actualización crea una versión nueva; nunca se modifica una versión publicada.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TemplateFile:
    path: str
    content: str


@dataclass(frozen=True)
class ProjectTemplate:
    template_id: str
    version: str
    title: str
    description: str
    category: str
    language: str
    files: tuple[TemplateFile, ...]

    @property
    def checksum(self) -> str:
        payload = {
            "id": self.template_id,
            "version": self.version,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "language": self.language,
            "files": [{"path": item.path, "content": item.content} for item in self.files],
        }
        canonical = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def public(self, *, include_files: bool = False) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": self.template_id,
            "version": self.version,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "language": self.language,
            "checksum": self.checksum,
            "file_count": len(self.files),
        }
        if include_files:
            result["files"] = [{"path": item.path, "content": item.content} for item in self.files]
        else:
            result["files"] = [item.path for item in self.files]
        return result


TEMPLATES: tuple[ProjectTemplate, ...] = (
    ProjectTemplate(
        template_id="python-library",
        version="1.0.0",
        title="Biblioteca Python",
        description="Paquete Python pequeño con función de ejemplo y pruebas unittest.",
        category="python",
        language="python",
        files=(
            TemplateFile(
                "README.md",
                """# {{project_name}}

Biblioteca Python creada con NEXARO Project Factory.

## Estructura

- `src/{{package_name}}/`: código del paquete.
- `tests/`: pruebas con unittest.

## Ejecutar las pruebas

```bash
python -m unittest discover -s tests -v
```
""",
            ),
            TemplateFile(
                "src/{{package_name}}/__init__.py",
                '''"""Funciones públicas de {{project_name}}."""


def greet(name: str) -> str:
    """Devuelve un saludo para una persona."""
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("name no puede estar vacío")
    return f"Hola, {clean_name}!"
''',
            ),
            TemplateFile(
                "tests/test_{{package_name}}.py",
                '''import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from {{package_name}} import greet


class GreetTests(unittest.TestCase):
    def test_greet_uses_the_supplied_name(self) -> None:
        self.assertEqual(greet("Ada"), "Hola, Ada!")

    def test_greet_rejects_an_empty_name(self) -> None:
        with self.assertRaises(ValueError):
            greet("   ")


if __name__ == "__main__":
    unittest.main()
''',
            ),
            TemplateFile(
                ".gitignore",
                """__pycache__/
*.py[cod]
.venv/
venv/
.coverage
.pytest_cache/
.ruff_cache/
""",
            ),
        ),
    ),
    ProjectTemplate(
        template_id="python-cli",
        version="1.0.0",
        title="Aplicación Python CLI",
        description="Aplicación de consola con punto de entrada y pruebas estándar.",
        category="python",
        language="python",
        files=(
            TemplateFile(
                "README.md",
                """# {{project_name}}

Aplicación de consola creada con NEXARO Project Factory.

## Ejecutar

```bash
python src/main.py
```

## Pruebas

```bash
python -m unittest discover -s tests -v
```
""",
            ),
            TemplateFile(
                "src/main.py",
                '''"""Punto de entrada de {{project_name}}."""


def main() -> int:
    print("{{project_name}} está listo.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            ),
            TemplateFile(
                "tests/test_main.py",
                '''import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from main import main


class MainTests(unittest.TestCase):
    def test_main_prints_a_ready_message(self) -> None:
        with patch("builtins.print") as output:
            self.assertEqual(main(), 0)
        output.assert_called_once_with("{{project_name}} está listo.")


if __name__ == "__main__":
    unittest.main()
''',
            ),
            TemplateFile(".gitignore", "__pycache__/\n*.py[cod]\n.venv/\nvenv/\n"),
        ),
    ),
    ProjectTemplate(
        template_id="web-static",
        version="1.0.0",
        title="Web estática",
        description="HTML semántico, CSS adaptable y JavaScript sin dependencias externas.",
        category="web",
        language="html-css-js",
        files=(
            TemplateFile(
                "README.md",
                """# {{project_name}}

Web estática creada con NEXARO Project Factory.

Abre `index.html` en el navegador. No requiere instalación ni dependencias externas.
""",
            ),
            TemplateFile(
                "index.html",
                """<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{{project_name}}">
  <title>{{project_name}}</title>
  <link rel="stylesheet" href="styles.css">
  <script src="app.js" defer></script>
</head>
<body>
  <main class="container">
    <h1>{{project_name}}</h1>
    <p id="status">Tu proyecto web está preparado.</p>
    <button id="action" type="button">Probar interacción</button>
  </main>
</body>
</html>
""",
            ),
            TemplateFile(
                "styles.css",
                """:root {
  color-scheme: light dark;
  font-family: system-ui, sans-serif;
}

body {
  margin: 0;
  min-height: 100vh;
  display: grid;
  place-items: center;
}

.container {
  width: min(42rem, calc(100% - 2rem));
  padding: 2rem;
}

button {
  padding: 0.7rem 1rem;
  font: inherit;
  cursor: pointer;
}
""",
            ),
            TemplateFile(
                "app.js",
                """const action = document.querySelector("#action");
const status = document.querySelector("#status");

action?.addEventListener("click", () => {
  if (status) status.textContent = "La interacción funciona.";
});
""",
            ),
        ),
    ),
)


def list_templates() -> list[dict[str, Any]]:
    return [template.public() for template in TEMPLATES]


def get_template(template_id: str, version: str) -> ProjectTemplate:
    for template in TEMPLATES:
        if template.template_id == template_id and template.version == version:
            return template
    raise KeyError(template_id)
