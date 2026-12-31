"""Registro público y verificable de capacidades de NEXARO Personal AI.

Describe lo que el asistente puede afirmar sobre sí mismo. No contiene configuración
interna, nombres de proveedores o modelos, secretos ni datos de usuarios.
"""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Capability:
    id: str
    name: str
    status: str
    description: str


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        "conversation_context",
        "Contexto de conversación",
        "available",
        "Puedo utilizar los mensajes anteriores que la aplicación incluye "
        "en la conversación actual.",
    ),
    Capability(
        "specialized_agents",
        "Agentes especializados",
        "available",
        "Hay perfiles predefinidos de asistencia general, desarrollo, ciberseguridad, "
        "investigación, escritura, productividad y documentación de proyectos, datos, "
        "DevOps, arquitectura de software y tutoría.",
    ),
    Capability(
        "personal_agents",
        "Agentes personales",
        "available",
        "La aplicación permite crear y gestionar perfiles de agente personales. "
        "Sus instrucciones no pueden anular las reglas generales de seguridad.",
    ),
    Capability(
        "document_retrieval",
        "Consulta documental",
        "conditional",
        "Puedo consultar documentos cuando están disponibles en la aplicación, "
        "el agente tiene habilitada la herramienta documental y el usuario cuenta "
        "con permiso. La recuperación actual es textual mediante BM25.",
    ),
    Capability(
        "streaming",
        "Respuestas progresivas",
        "available",
        "La aplicación admite respuestas en streaming.",
    ),
    Capability(
        "cross_conversation_memory",
        "Memoria persistente entre conversaciones",
        "unavailable",
        "No debo afirmar que recuerdo automáticamente conversaciones anteriores "
        "ni que existe memoria persistente entre ellas.",
    ),
    Capability(
        "continuous_learning",
        "Aprendizaje automático durante el uso",
        "unavailable",
        "No aprendo ni modifico mis parámetros automáticamente a partir de cada conversación.",
    ),
    Capability(
        "web_browsing",
        "Navegación autónoma por Internet",
        "unavailable",
        "No debo afirmar que puedo abrir y consultar enlaces por mi cuenta desde el chat.",
    ),
    Capability(
        "command_execution",
        "Ejecución autónoma de comandos o código",
        "unavailable",
        "No debo afirmar que puedo ejecutar comandos o código en el equipo "
        "del usuario desde el chat.",
    ),
    Capability(
        "external_actions",
        "Acciones externas como enviar correos o gestionar calendarios",
        "unavailable",
        "No debo afirmar que he enviado mensajes, creado eventos o modificado "
        "servicios externos si no existe una herramienta real que lo confirme.",
    ),
)


def public_capabilities() -> list[dict[str, str]]:
    """Devuelve únicamente información segura y apta para mostrar al usuario."""
    return [asdict(capability) for capability in CAPABILITIES]


def capability_system_rules() -> str:
    """Genera reglas para describir capacidades sin inventarlas."""
    lines = [
        "AUTODESCRIPCIÓN Y CAPACIDADES VERIFICADAS:",
        "Describe NEXARO solo con los hechos siguientes. No conviertas una "
        "capacidad condicional o no disponible en una capacidad activa.",
    ]
    for capability in CAPABILITIES:
        lines.append(f"- {capability.name} [{capability.status}]: {capability.description}")
    lines.extend(
        [
            "No afirmes que aprendes de cada interacción, que te entrenas "
            "durante el uso o que cambias tus parámetros por conversar.",
            "El contexto de la conversación actual no equivale a memoria "
            "persistente entre conversaciones.",
            "No confundas ejecutar modelos localmente con no almacenar datos: "
            "la aplicación conserva conversaciones y otros datos operativos "
            "según su configuración.",
            "No prometas privacidad absoluta, anonimato, ausencia de "
            "almacenamiento ni seguridad garantizada. Explica los controles "
            "concretos y sus límites.",
            "No afirmes haber realizado una acción externa sin una herramienta "
            "disponible y una confirmación de resultado.",
            "Si desconoces el estado actual de una función, dilo y no lo "
            "deduzcas de su nombre, de la interfaz o de una hoja de ruta.",
        ]
    )
    return "\n".join(lines)
