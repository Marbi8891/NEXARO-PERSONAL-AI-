"""Currículo original de NEXARO (ADR-0032). No incluye contenido de terceros.

Vive en el código para que una actualización de la aplicación actualice también las lecciones
(sin copias en la base que se queden desfasadas). Los ids de curso y lección son estables: el
progreso de los usuarios se guarda con ellos; no se reutiliza un id para otra lección.
"""

from typing import Any

COURSES: list[dict[str, Any]] = [
    {
        "id": "python-fundamentos",
        "title": "Python: fundamentos",
        "description": "Aprende los conceptos básicos de Python con explicaciones y ejercicios originales.",
        "category": "programacion",
        "level": "principiante",
        "lessons": [
            {
                "id": "py-01",
                "title": "Variables y tipos de datos",
                "order": 1,
                "content": '# Variables y tipos de datos\n\nUna variable es un nombre que permite reutilizar un valor. Python asigna el tipo según el valor que recibe.\n\n```python\nnombre = "Ana"\nedad = 25\nactivo = True\nprecio = 19.95\n```\n\nTipos habituales: `str` (texto), `int` (entero), `float` (decimal) y `bool` (verdadero o falso).\n\nPrueba `type(valor)` para consultar el tipo.',
                "exercise": "Crea variables para tu nombre, edad y si estás estudiando. Muestra cada valor y su tipo con print() y type().",
            },
            {
                "id": "py-02",
                "title": "Operadores",
                "order": 2,
                "content": "# Operadores\n\nPython permite operar con números, comparar valores y combinar condiciones.\n\n```python\na = 8\nb = 3\nprint(a + b)  # suma\nprint(a // b) # división entera\nprint(a % b)  # resto\nprint(a ** b) # potencia\n```\n\nLas comparaciones (`==`, `!=`, `>`, `<`, `>=`, `<=`) devuelven un booleano.\n\n`and`, `or` y `not` combinan condiciones.",
                "exercise": "Calcula el precio final de un producto de 80 euros después de aplicar un descuento del 15 %. Guarda el precio original, porcentaje y resultado en variables.",
            },
            {
                "id": "py-03",
                "title": "Condicionales",
                "order": 3,
                "content": '# Condicionales\n\n`if`, `elif` y `else` permiten ejecutar bloques según una condición. La indentación define el bloque.\n\n```python\nnota = 7\nif nota >= 5:\n    print("Aprobado")\nelse:\n    print("Suspenso")\n```\n\nPuedes encadenar condiciones con `elif`.',
                "exercise": "Pide al usuario una edad con input(). Indica si es menor de edad, adulto o tiene 65 años o más. Convierte la entrada a int y valida el caso básico.",
            },
            {
                "id": "py-04",
                "title": "Bucles",
                "order": 4,
                "content": "# Bucles\n\n`for` recorre elementos o rangos. `while` repite mientras una condición sea verdadera.\n\n```python\nfor numero in range(1, 6):\n    print(numero)\n\ncontador = 0\nwhile contador < 3:\n    contador += 1\n```\n\n`break` termina un bucle y `continue` pasa a la siguiente iteración.",
                "exercise": "Escribe un programa que muestre los números del 1 al 20 y calcule la suma total. Después, modifica el programa para mostrar solo los pares.",
            },
        ],
    }
]
