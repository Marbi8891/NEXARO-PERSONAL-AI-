import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.router import ROUTER_TASKS
from nexaro_api.assist import ai_http_error
from nexaro_api.deps import (
    Ctx,
    CurrentUser,
    acquire_generation,
    check_org_permission,
    client_ip,
    validate_origin,
)
from nexaro_api.schemas import ChatRequest, ConversationRenameRequest
from nexaro_core.security.prompt_injection import inspect_prompt
from nexaro_core.audit import record_event
from nexaro_core.audit.service import Outcome
from products.personal_ai import attachments, custom_agents, org_agents, projects
from products.personal_ai.agents import AgentToolPolicyError, permission_for_tool, public_agents
from products.personal_ai.custom_agents import AgentNotFoundError, AgentProfile
from products.personal_ai.service import ConversationNotFoundError

router = APIRouter(prefix="/api", tags=["personal-ai"])

NOT_FOUND = HTTPException(status_code=404, detail="Conversación no encontrada")


@router.get("/agents")
def list_agents(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    """Agentes que el usuario puede usar en el chat: los predefinidos (ADR-0022), sus agentes
    personales activos y los de sus organizaciones (ADR-0024). Nunca los prompts de los
    predefinidos ni las instrucciones de los de organización."""
    with ctx.database.connect() as db:
        own = [a for a in custom_agents.list_agents(db, user["id"]) if a["status"] == "active"]
        shared = org_agents.usable_agents(db, user["id"])
    personal = [
        {
            "id": a["id"],
            "name": a["name"],
            "description": a["description"],
            "tools": a["tools"],
            "custom": True,
            "scope": "personal",
            "base_agent": a["base_agent"],
            "model": a["model"],
        }
        for a in own
    ]
    organization = [
        {
            "id": a["id"],
            "name": a["name"],
            "description": a["description"],
            "tools": a["tools"],
            "custom": True,
            "scope": "organization",
            "organization_id": a["organization_id"],
            "organization_name": a["organization_name"],
            "base_agent": a["base_agent"],
            "model": a["model"],
        }
        for a in shared
    ]
    return {"agents": [*public_agents(), *personal, *organization]}


def resolve_agent(ctx: Ctx, user_id: str, agent_id: str) -> AgentProfile:
    """Perfil del agente pedido; 422 igual si no existe, es de otro usuario, de una organización
    en la que no puede usar agentes o está desactivado."""
    try:
        with ctx.database.connect() as db:
            return org_agents.resolve_profile(db, user_id, agent_id)
    except AgentNotFoundError:
        raise HTTPException(status_code=422, detail="Agente no disponible") from None


@router.get("/models")
async def list_models(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    """Modelos que el usuario puede elegir en el chat, descubiertos en el proveedor (no fijos
    en código). `available` false: el proveedor no responde; no se inventa la lista."""
    describe = getattr(ctx.provider, "available_models", None)
    if describe is None:
        return {
            "provider": None,
            "cloud": None,
            "default_model": ctx.personal_ai.model,
            "selectable": False,
            "available": None,
            "default_installed": None,
            "fallback": [],
            "models": [],
            "router": {"available": False, "tasks": list(ROUTER_TASKS)},
        }
    info: dict[str, Any] = await describe()
    # NEXARO Router (ADR-0032): disponible si el proveedor sabe listar modelos.
    info["router"] = {"available": bool(info.get("selectable")), "tasks": list(ROUTER_TASKS)}
    return info


@router.post("/chat")
async def chat(request: Request, body: ChatRequest, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    validate_origin(request, ctx)
    profile = resolve_agent(ctx, user["id"], body.agent_id)
    document_org = _document_scope(request, ctx, user, body, profile)
    files = await _attachments(ctx, user, body)
    _sentinel_check(body.message, files)
    lease = acquire_generation(ctx, f"user:{user['id']}")

    try:
        outcome = await ctx.personal_ai.chat(
            user["id"],
            body.message,
            body.conversation_id,
            document_organization_id=document_org,
            agent=profile.base_agent,
            model=body.model,
            profile=profile,
            project_id=body.project_id,
            attachments=files,
            temperature=body.temperature,
        )
    except ConversationNotFoundError:
        raise NOT_FOUND from None
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise ai_http_error(exc) from exc
    finally:
        lease.release()

    response: dict[str, Any] = {
        "conversation_id": outcome.conversation_id,
        "answer": outcome.answer,
        "agent": body.agent_id,
    }
    if outcome.attachments is not None:
        response["attachments"] = outcome.attachments
    if outcome.routing is not None:
        response["routing"] = outcome.routing
    if outcome.sources is not None:
        response["sources"] = outcome.sources
        _record_tool(request, ctx, user, body, "success", sources=len(outcome.sources))
    return response


def _sentinel_check(message: str, files: list[attachments.Attachment] | None) -> None:
    """Bloquea instrucciones de inyección de alta confianza antes de abrir un turno."""
    sources = [("user", message)]
    sources.extend((f"attachment:{item.name}", item.text) for item in (files or []) if item.text)
    for source, content in sources:
        result = inspect_prompt(content or "", source=source)
        if result.decision == "block":
            # No se registra el contenido ni el fragmento coincidente.
            import logging

            logging.getLogger("nexaro.sentinel").warning(
                "prompt_injection_blocked source=%s categories=%s risk=%.2f",
                "attachment" if source.startswith("attachment:") else source,
                ",".join(sorted({finding.category for finding in result.findings})),
                result.risk_score,
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    "Solicitud bloqueada por NEXARO SENTINEL: se ha detectado "
                    "una instrucción potencialmente maliciosa."
                ),
            )


def _record_tool(
    request: Request,
    ctx: Ctx,
    user: dict[str, Any],
    body: ChatRequest,
    outcome: Outcome,
    **details: Any,
) -> None:
    """Acción de un agente con una herramienta: quién, qué agente, qué herramienta y sobre qué
    organización. Nunca el contenido del mensaje ni de los documentos."""
    with ctx.database.connect() as db:
        record_event(
            db,
            "agent.tool",
            outcome,
            actor_user_id=user["id"],
            target_type="organization",
            target_id=body.document_organization_id,
            ip=client_ip(request),
            details={"agent": body.agent_id, "tool": "documents", **details},
        )


def _document_scope(
    request: Request, ctx: Ctx, user: dict[str, Any], body: ChatRequest, profile: AgentProfile
) -> str | None:
    """Documentos solo si el usuario los pide, el agente tiene la herramienta y el usuario es
    miembro con el permiso que exige."""
    if body.document_organization_id is None:
        return None
    try:
        permission = permission_for_tool(profile.tools, "documents")
    except AgentToolPolicyError as error:
        _record_tool(request, ctx, user, body, "denied", reason=error.reason)
        raise HTTPException(
            status_code=403, detail="Este agente no puede consultar documentos"
        ) from None
    check_org_permission(ctx, request, user, body.document_organization_id, permission)
    return body.document_organization_id


async def _attachments(
    ctx: Ctx, user: dict[str, Any], body: ChatRequest
) -> list[attachments.Attachment] | None:
    """Resuelve los adjuntos con el usuario de la sesión (nunca con datos del cliente) y extrae
    su texto fuera del bucle de eventos. Ajeno o inexistente: 404 sin decir cuál."""
    if not body.file_ids:
        return None

    def load() -> list[attachments.Attachment]:
        with ctx.database.connect() as db:
            return attachments.load_attachments(db, user["id"], body.file_ids)

    try:
        return await asyncio.to_thread(load)
    except attachments.AttachmentNotFoundError:
        raise HTTPException(status_code=404, detail="Archivo adjunto no encontrado") from None


def _sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def chat_stream(
    request: Request, body: ChatRequest, user: CurrentUser, ctx: Ctx
) -> StreamingResponse:
    """Respuesta en streaming (SSE): start, token*, done | error."""
    validate_origin(request, ctx)
    profile = resolve_agent(ctx, user["id"], body.agent_id)
    document_org = _document_scope(request, ctx, user, body, profile)
    files = await _attachments(ctx, user, body)
    _sentinel_check(body.message, files)
    lease = acquire_generation(ctx, f"user:{user['id']}")
    try:
        conversation_id, events = await ctx.personal_ai.open_stream(
            user["id"],
            body.message,
            body.conversation_id,
            document_organization_id=document_org,
            agent=profile.base_agent,
            model=body.model,
            profile=profile,
            project_id=body.project_id,
            attachments=files,
            temperature=body.temperature,
        )
        # Qué usa este mensaje (ADR-0027): proyecto, documentos, agente y modelo. Va en `start`
        # (campo aditivo) para no cambiar la secuencia de eventos que ya consumen los clientes.
        with ctx.database.connect() as db:
            stored = projects.message_context(db, user["id"], conversation_id)
        context = {
            "project": stored["project"],
            "documents_organization_id": document_org,
            "agent": body.agent_id,
            "model": body.model or stored["model"] or profile.model or "auto",
            "attachments": len(files or []),  # el detalle llega en el evento `attachments`
        }
    except BaseException as exc:
        lease.release()
        if isinstance(exc, ConversationNotFoundError):
            raise NOT_FOUND from None
        raise

    if document_org is not None:
        _record_tool(request, ctx, user, body, "success")

    async def body_iter() -> AsyncIterator[str]:
        yield _sse(
            {
                "event": "start",
                "conversation_id": conversation_id,
                "agent": body.agent_id,
                "context": context,
            }
        )
        try:
            async for event in events:
                yield _sse(event)
        finally:
            # Cierra el flujo del modelo (y con él la conexión con Ollama) si el cliente se va.
            await events.aclose()  # type: ignore[attr-defined]
            lease.release()

    return StreamingResponse(
        body_iter(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations")
def list_conversations(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    return {"conversations": ctx.personal_ai.list_conversations(user["id"])}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        return ctx.personal_ai.get_conversation(user["id"], conversation_id)
    except ConversationNotFoundError:
        raise NOT_FOUND from None


@router.patch("/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: str,
    body: ConversationRenameRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    """Título propio para una conversación del usuario; 404 si no existe o es de otro."""
    validate_origin(request, ctx)
    try:
        title = ctx.personal_ai.rename_conversation(user["id"], conversation_id, body.title)
    except ConversationNotFoundError:
        raise NOT_FOUND from None
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    with ctx.database.connect() as db:
        # Sin el título en la auditoría: es contenido del usuario.
        record_event(
            db,
            "conversation.rename",
            "success",
            actor_user_id=user["id"],
            target_type="conversation",
            target_id=conversation_id,
            ip=client_ip(request),
        )
    return {"id": conversation_id, "title": title}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    conversation_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> None:
    validate_origin(request, ctx)
    # Mismo tope de operaciones simultáneas por usuario que el chat, sin gastar su ritmo por minuto.
    lease = acquire_generation(ctx, f"user:{user['id']}", rate_limit=False)
    try:
        try:
            ctx.personal_ai.delete_conversation(user["id"], conversation_id)
        except ConversationNotFoundError:
            raise NOT_FOUND from None
        with ctx.database.connect() as db:
            record_event(
                db,
                "conversation.delete",
                "success",
                actor_user_id=user["id"],
                target_type="conversation",
                target_id=conversation_id,
                ip=client_ip(request),
            )
    finally:
        lease.release()
