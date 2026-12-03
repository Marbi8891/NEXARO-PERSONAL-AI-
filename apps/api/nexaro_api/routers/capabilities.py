"""Consulta autenticada de la identidad y capacidades públicas de NEXARO."""

from typing import Any

from fastapi import APIRouter

from nexaro_api.deps import CurrentUser
from products.personal_ai.agents import public_agents
from products.personal_ai.self_awareness import public_capabilities

router = APIRouter(prefix="/api", tags=["self-awareness"])


@router.get("/capabilities")
def capabilities(user: CurrentUser) -> dict[str, Any]:
    """Devuelve capacidades declaradas y agentes integrados, sin datos de infraestructura."""
    items = public_capabilities()
    counts = {
        status: sum(1 for item in items if item["status"] == status)
        for status in ("available", "conditional", "unavailable")
    }
    return {
        "identity": {
            "name": "NEXARO Personal AI",
            "description": (
                "Plataforma modular de inteligencia artificial con modelos, "
                "agentes especializados y herramientas sujetas a permisos."
            ),
            "principle": "Las capacidades se describen según su implementación verificada.",
        },
        "capabilities": items,
        "agents": public_agents(),
        "summary": counts,
    }
