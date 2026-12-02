"""Generación de una sola respuesta (sin conversación) para las experiencias: Writing y Data Lab.

Mismo camino y mismos controles que el resto de llamadas al modelo: guardia de temas, límite de
peticiones y de generaciones abiertas, gateway (respaldo, cortacircuitos, registro de uso) y
errores sin detalles internos. El prompt de sistema es siempre el de la plataforma más las reglas
de la experiencia: el usuario no puede sustituirlo.
"""

import sqlite3
from typing import Any

from fastapi import HTTPException

from ai_gateway.errors import PolicyError, ProviderError, describe_error
from ai_gateway.router import ROUTER_MODEL, Task, select_model, temperature_for_task
from ai_gateway.schemas import ChatMessage, CompletionRequest
from nexaro_api.context import AppContext
from nexaro_api.deps import acquire_generation
from products.personal_ai import org_agents
from products.personal_ai.agents import AGENTS
from products.personal_ai.custom_agents import AgentNotFoundError, AgentProfile
from products.personal_ai.guard import REFUSAL, restricted_topic
from products.personal_ai.projects import get_project
from products.personal_ai.prompts import build_system_prompt


def ai_http_error(exc: Exception, *, structured: bool = True) -> HTTPException:
    """Respuesta HTTP para un fallo de IA, con la causa (modelo no descargado, timeout, memoria,
    Ollama caído...) y sin detalles internos. `structured`: detail = {code, message}; si no, solo
    el mensaje (API pública /api/v1, cuyo contrato es un texto)."""
    info = describe_error(exc)
    detail: Any = {"code": info.code, "message": info.message} if structured else info.message
    return HTTPException(status_code=info.status, detail=detail)


def project_context(
    db: sqlite3.Connection, user_id: str, project_id: str | None
) -> dict[str, Any] | None:
    """Proyecto del usuario para una experiencia (ADR-0029), o None. Ajeno o inexistente:
    ProjectNotFoundError (el router responde 404, como en /api/projects)."""
    return None if project_id is None else get_project(db, user_id, project_id)


def experience_profile(
    db: sqlite3.Connection, user_id: str, project: dict[str, Any] | None, default: str
) -> AgentProfile:
    """Agente de una experiencia (ADR-0031): el del proyecto, con el MISMO perfil que el chat
    (integrado, personal activo o de organización con `agents:run`); si el proyecto no tiene o ya
    no se puede usar (desactivado, sin permiso), el integrado propio de la experiencia."""
    agent = (project or {}).get("agent")
    if agent:
        try:
            return org_agents.resolve_profile(db, user_id, agent)
        except AgentNotFoundError:
            pass
    return AgentProfile(default, default, "", AGENTS[default].tools, None)


def _model(model: str | None) -> str | None:
    return None if model in (None, "auto") else model


async def _route(
    ctx: AppContext, model: str | None, message: str, task: Task | None
) -> tuple[str | None, list[str] | None, dict[str, Any] | None]:
    """«router» (ADR-0032) también en las experiencias: devuelve candidatos automáticos."""
    if model != ROUTER_MODEL:
        return _model(model), None, None
    capability_loader = getattr(ctx.provider, "model_capabilities", None)
    lister = capability_loader or getattr(ctx.provider, "available_models", None)
    info: dict[str, Any] = await lister() if lister is not None else {}
    installed = info.get("models", []) if info.get("available") else []
    routing = select_model(
        message,
        installed,
        ctx.personal_ai.router_overrides,
        task=task,
        model_metadata=installed,
    )
    return None, list(routing.candidates) or None, routing.to_dict(ctx.personal_ai.model)


async def complete_once(
    ctx: AppContext,
    user: dict[str, Any],
    *,
    rules: str,
    message: str,
    screened: str,
    experience: str,
    profile: AgentProfile,
    model: str | None = None,
    project: dict[str, Any] | None = None,
    temperature: float | None = None,
    task: Task | None = None,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """`screened`: lo que escribió el usuario (instrucción o pregunta), para la guardia de temas.
    `experience`: quién llama, para el registro de uso (ADR-0029). `profile`: agente ya
    resuelto (`experience_profile`); sus reglas e instrucciones entran como en el chat.
    `project`: proyecto ya comprobado del usuario (ADR-0027). Modelo: `model`, si no el del
    perfil, si no automático («router»: lo elige NEXARO Router con `task`). Devuelve `{text,
    refused, model, routing}`; `refused` si la guardia bloquea la petición (no llega al
    modelo); `model`: el que respondió de verdad (respaldo incluido)."""
    if restricted_topic(screened) is not None:
        return {"text": REFUSAL, "refused": True, "model": None, "routing": None}
    system = build_system_prompt(profile.base_agent, profile.instructions, project) + rules
    lease = acquire_generation(ctx, f"user:{user['id']}")
    try:
        override, candidates, routing = await _route(ctx, model or profile.model, message, task)
        result = await ctx.provider.complete(
            CompletionRequest(
                model=ctx.personal_ai.model,
                messages=[
                    ChatMessage(role="system", content=system),
                    ChatMessage(role="user", content=message),
                ],
                user_id=user["id"],
                experience=experience,
                agent=profile.base_agent,
                project_id=project["id"] if project else None,
                temperature=(
                    temperature
                    if temperature is not None or routing is None
                    else temperature_for_task(routing["task"])
                ),
                max_output_tokens=max_output_tokens,
            ).model_copy(
                update={
                    "model_override": override,
                    "model_candidates": candidates,
                    "router_task": routing.get("task") if routing else None,
                    "router_complexity": routing.get("complexity") if routing else None,
                    "router_reason": routing.get("reason") if routing else None,
                }
            )
        )
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise ai_http_error(exc) from exc
    finally:
        lease.release()
    truncated = bool(result.metrics and result.metrics.done_reason == "length")
    return {
        "text": result.content,
        "refused": False,
        "model": result.model,
        "routing": routing,
        "truncated": truncated,
    }
