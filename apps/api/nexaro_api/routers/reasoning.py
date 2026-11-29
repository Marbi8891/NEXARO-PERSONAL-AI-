"""APEX, fase 1 (ADR-0032): planes explícitos de solo lectura.

No llama a modelos, no ejecuta herramientas y no guarda nada: no hay datos de usuario que aislar
más allá de exigir sesión. El texto de la tarea no se registra.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, validate_origin
from products.reasoning.planner import plan_task

router = APIRouter(prefix="/api/reasoning", tags=["reasoning"])


class PlanRequest(BaseModel):
    task: str = Field(min_length=1, max_length=12000)


@router.post("/plan")
def create_plan(request: Request, body: PlanRequest, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    if not body.task.strip():
        raise HTTPException(status_code=422, detail="Describe la tarea")
    return {**plan_task(body.task).to_dict(), "mode": "planning", "autonomy": "read-only"}


@router.get("/status")
def reasoning_status(user: CurrentUser) -> dict[str, Any]:
    """Qué hace hoy APEX y qué no (sin anunciar modos que no existen)."""
    return {
        "engine": "NEXARO APEX",
        "stage": "planning",
        "implemented": ["clasificación de la tarea", "plan con pasos", "criterios de verificación"],
        "not_implemented": [
            "ejecución de herramientas",
            "estado persistente de tareas",
            "revisión del plan con un modelo",
            "verificador independiente",
        ],
    }
