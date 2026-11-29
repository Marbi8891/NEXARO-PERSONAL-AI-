"""Generación de una sola respuesta (sin conversación) para las experiencias: Writing y Data Lab.

Mismo camino y mismos controles que el resto de llamadas al modelo: guardia de temas, límite de
peticiones y de generaciones abiertas, gateway (respaldo, cortacircuitos, registro de uso) y
errores sin detalles internos. El prompt de sistema es siempre el de la plataforma más las reglas
de la experiencia: el usuario no puede sustituirlo.
"""

import sqlite3
from typing import Any

from fastapi import HTTPException

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.schemas import ChatMessage, CompletionRequest
from nexaro_api.context import AppContext
from nexaro_api.deps import acquire_generation
from products.personal_ai.agents import AGENTS
from products.personal_ai.guard import REFUSAL, restricted_topic
from products.personal_ai.projects import get_project
from products.personal_ai.prompts import build_system_prompt


def project_context(
    db: sqlite3.Connection, user_id: str, project_id: str | None
) -> dict[str, Any] | None:
    """Proyecto del usuario para una experiencia (ADR-0029), o None. Ajeno o inexistente:
    ProjectNotFoundError (el router responde 404, como en /api/projects)."""
    return None if project_id is None else get_project(db, user_id, project_id)


def preferred_agent(project: dict[str, Any] | None, default: str) -> str:
    """El agente integrado preferido del proyecto, si lo hay; si no, el de la experiencia.
    Los agentes personales no se aplican aquí todavía: ADR-0029, «Pendiente»."""
    agent = (project or {}).get("agent")
    return agent if agent in AGENTS else default


async def complete_once(
    ctx: AppContext,
    user: dict[str, Any],
    *,
    rules: str,
    message: str,
    screened: str,
    experience: str,
    model: str | None = None,
    agent: str = "general",
    project: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """`screened`: lo que escribió el usuario (instrucción o pregunta), para la guardia de temas.
    `experience`: quién llama, para el registro de uso (ADR-0029). `project`: proyecto ya
    comprobado del usuario; sus instrucciones entran igual que en el chat (ADR-0027).
    Devuelve `{text, refused}`; `refused` si la guardia bloquea la petición (no llega al modelo)."""
    if restricted_topic(screened) is not None:
        return {"text": REFUSAL, "refused": True}
    lease = acquire_generation(ctx, f"user:{user['id']}")
    try:
        result = await ctx.provider.complete(
            CompletionRequest(
                model=ctx.personal_ai.model,
                messages=[
                    ChatMessage(
                        role="system", content=build_system_prompt(agent, "", project) + rules
                    ),
                    ChatMessage(role="user", content=message),
                ],
                user_id=user["id"],
                experience=experience,
                agent=agent,
                project_id=project["id"] if project else None,
            ).model_copy(update={"model_override": None if model in (None, "auto") else model})
        )
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail="Error al consultar el servicio de IA") from exc
    finally:
        lease.release()
    return {"text": result.content, "refused": False}
