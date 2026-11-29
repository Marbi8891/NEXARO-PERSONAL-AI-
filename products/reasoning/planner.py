"""Planificador determinista de APEX, fase 1 (ADR-0032).

Convierte una tarea en un plan con pasos, criterios de éxito y verificación. No llama a ningún
modelo, no ejecuta herramientas, no guarda nada y no tiene efectos: el plan es una guía que se
revisa al ejecutarlo. La clasificación es por reglas (español e inglés) y puede fallar: con
dudas devuelve «general».
"""

import re
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Literal

TaskType = Literal["coding", "research", "writing", "analysis", "general"]
Complexity = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class PlanStep:
    id: str
    title: str
    description: str
    success_criteria: list[str]
    requires_approval: bool = False


@dataclass(frozen=True)
class TaskPlan:
    plan_id: str
    task: str
    task_type: TaskType
    complexity: Complexity
    steps: list[PlanStep]
    verification: list[str]
    safety_notes: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Orden: la intención de análisis manda sobre sustantivos como «repositorio».
_PATTERNS: tuple[tuple[TaskType, re.Pattern[str]], ...] = (
    (
        "analysis",
        re.compile(
            r"\b(analy[sz]\w*|anali[zc]\w*|an[aá]lisis|audit\w*|revis\w*|review\w*|"
            r"eval[uú]\w*|diagn[oó]s\w*|assessment)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "research",
        re.compile(
            r"\b(research\w*|investig\w*|busca\w*|search\w*|compar\w*|fuentes|sources|"
            r"latest|[uú]ltim[oa]s novedades)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "coding",
        re.compile(
            r"\b(c[oó]digo|code|coding|program\w*|implement\w*|bug|fix|arregla\w*|"
            r"repositorio|repository|repo|api|software|script|test\w*|prueba\w*)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "writing",
        re.compile(
            r"\b(write|escrib\w*|redact\w*|draft|borrador|email|correo|carta|letter|"
            r"documento|document|art[ií]culo|article|rewrite|reescrib\w*|tradu\w*|translate)\b",
            re.IGNORECASE,
        ),
    ),
)

_Step = tuple[str, str, list[str]]
_TEMPLATES: dict[TaskType, list[_Step]] = {
    "coding": [
        ("Inspeccionar", "Revisar el código, la arquitectura, los requisitos y las pruebas relacionadas.", ["Archivos afectados y restricciones identificados"]),
        ("Planificar cambios", "Dividir la implementación en cambios pequeños y detectar riesgos de compatibilidad.", ["Cada cambio tiene alcance y criterio de aceptación"]),
        ("Implementar", "Hacer el cambio coherente más pequeño respetando las convenciones existentes.", ["La implementación se ajusta al alcance acordado"]),
        ("Verificar", "Ejecutar pruebas específicas, comprobaciones estáticas y pruebas de regresión.", ["Las comprobaciones pasan o los fallos quedan documentados"]),
        ("Informar", "Resumir cambios, archivos, comprobaciones, limitaciones y siguientes pasos.", ["Resultados reproducibles y descritos con exactitud"]),
    ],
    "research": [
        ("Definir", "Concretar la pregunta, el periodo y qué evidencia la respondería.", ["Alcance y criterios de evidencia explícitos"]),
        ("Recopilar", "Reunir información de fuentes primarias y fiables.", ["Cada afirmación tiene fuente"]),
        ("Contrastar", "Comparar fuentes, fechas, desacuerdos e incertidumbre.", ["Conflictos y lagunas identificados"]),
        ("Sintetizar", "Ordenar los hallazgos en torno a la decisión o pregunta.", ["La respuesta distingue hechos de inferencias"]),
    ],
    "writing": [
        ("Entender", "Identificar público, propósito, tono, formato y datos necesarios.", ["Requisitos recogidos"]),
        ("Redactar", "Escribir un primer borrador completo solo con información disponible.", ["Están todas las secciones pedidas"]),
        ("Revisar", "Comprobar claridad, coherencia, ortografía, respaldo de los datos y tono.", ["Borrador listo o lagunas señaladas"]),
    ],
    "analysis": [
        ("Plantear", "Definir la pregunta, el alcance, los supuestos y los criterios de evaluación.", ["Criterios de análisis explícitos"]),
        ("Revisar la evidencia", "Examinar los datos o el material y extraer los hechos relevantes.", ["Evidencia trazable"]),
        ("Evaluar", "Contrastar hipótesis e identificar riesgos, alternativas y limitaciones.", ["Razonamiento e incertidumbre registrados"]),
        ("Concluir", "Presentar hallazgos, implicaciones y recomendaciones prácticas.", ["Las recomendaciones se siguen de la evidencia"]),
    ],
    "general": [
        ("Aclarar", "Identificar el resultado buscado, las restricciones y la información que falta.", ["Objetivo y restricciones entendidos"]),
        ("Resolver", "Avanzar por pasos ordenados con métodos adecuados.", ["Se produce el resultado pedido"]),
        ("Comprobar", "Revisar exactitud, completitud y utilidad del resultado.", ["Errores y limitaciones declarados"]),
    ],
}  # fmt: skip

_VERIFICATION: dict[TaskType, list[str]] = {
    "coding": ["Pruebas o comprobaciones ejecutadas y su salida registrada", "Sin cambios ajenos ni secretos", "Limitaciones conocidas enumeradas"],
    "research": ["Enlaces y fechas de las fuentes cuando existan", "Sin afirmaciones sin respaldo", "Incertidumbre y evidencia contradictoria declaradas"],
    "writing": ["Se conservan todos los datos aportados", "Sin detalles ni referencias inventados", "Idioma y formato revisados"],
    "analysis": ["Evidencia separada de inferencia", "Supuestos y limitaciones declarados", "Las conclusiones responden a la pregunta"],
    "general": ["El resultado cumple el objetivo", "Supuestos importantes declarados", "Resultado revisado en busca de errores evidentes"],
}  # fmt: skip

SAFETY_NOTES = [
    "Planificar no autoriza acciones externas ni cambios en archivos.",
    "Las acciones destructivas, económicas, de cuentas, despliegue o publicación exigen aprobación explícita.",
    "El plan puede revisarse cuando nueva evidencia cambie la tarea.",
]  # fmt: skip


def classify_task(task: str) -> TaskType:
    for kind, pattern in _PATTERNS:
        if pattern.search(task):
            return kind
    return "general"


def _complexity(words: int) -> Complexity:
    return "low" if words < 12 else "medium" if words < 45 else "high"


def plan_task(task: str) -> TaskPlan:
    clean = " ".join(task.split())
    kind = classify_task(clean)
    steps = [
        PlanStep(f"S{index}", title, description, criteria)
        for index, (title, description, criteria) in enumerate(_TEMPLATES[kind], start=1)
    ]
    return TaskPlan(
        plan_id=f"apx_{uuid.uuid4().hex[:12]}",
        task=clean,
        task_type=kind,
        complexity=_complexity(len(clean.split())),
        steps=steps,
        verification=list(_VERIFICATION[kind]),
        safety_notes=list(SAFETY_NOTES),
    )
