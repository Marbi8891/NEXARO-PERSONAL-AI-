"""Generación de una sola respuesta (sin conversación) para las experiencias: Writing y Data Lab.

Mismo camino y mismos controles que el resto de llamadas al modelo: guardia de temas, límite de
peticiones y de generaciones abiertas, gateway (respaldo, cortacircuitos, registro de uso) y
errores sin detalles internos. El prompt de sistema es siempre el de la plataforma más las reglas
de la experiencia: el usuario no puede sustituirlo.
"""

from typing import Any

from fastapi import HTTPException

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.schemas import ChatMessage, CompletionRequest
from nexaro_api.context import AppContext
from nexaro_api.deps import acquire_generation
from products.personal_ai.guard import REFUSAL, restricted_topic
from products.personal_ai.prompts import build_system_prompt


async def complete_once(
    ctx: AppContext,
    user: dict[str, Any],
    *,
    rules: str,
    message: str,
    screened: str,
    model: str | None = None,
    agent: str = "general",
) -> dict[str, Any]:
    """`screened`: lo que escribió el usuario (instrucción o pregunta), para la guardia de temas.
    Devuelve `{text, refused}`; `refused` si la guardia bloquea la petición (no llega al modelo)."""
    if restricted_topic(screened) is not None:
        return {"text": REFUSAL, "refused": True}
    lease = acquire_generation(ctx, f"user:{user['id']}")
    try:
        result = await ctx.provider.complete(
            CompletionRequest(
                model=ctx.personal_ai.model,
                messages=[
                    ChatMessage(role="system", content=build_system_prompt(agent) + rules),
                    ChatMessage(role="user", content=message),
                ],
                user_id=user["id"],
            ).model_copy(update={"model_override": None if model in (None, "auto") else model})
        )
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail="Error al consultar el servicio de IA") from exc
    finally:
        lease.release()
    return {"text": result.content, "refused": False}
