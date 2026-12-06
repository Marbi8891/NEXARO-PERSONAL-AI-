"""Casos de uso de NEXARO Personal AI: conversaciones y chat. No conoce HTTP."""

import asyncio
import logging
import re
import sqlite3
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any

from ai_gateway.errors import PolicyError, ProviderError, describe_error
from ai_gateway.gateway import model_installed
from ai_gateway.providers.base import ChatProvider
from ai_gateway.router import DEFAULT_PREFERENCES, ROUTER_MODEL, Routing, select_model
from ai_gateway.schemas import ChatMessage, CompletionRequest
from ai_gateway.streaming import stream_completion
from nexaro_core.database import Database, begin_write
from nexaro_core.security.prompt_injection import (
    OUTPUT_BLOCK_MESSAGE,
    OUTPUT_GUARD_HOLDBACK_CHARS,
    inspect_output,
    inspect_prompt,
)
from nexaro_core.timeseries import fill_days, last_days
from products.personal_ai import attachments as att
from products.personal_ai import documents as docs
from products.personal_ai import projects
from products.personal_ai.agents import get_agent
from products.personal_ai.custom_agents import AgentProfile
from products.personal_ai.guard import REFUSAL, restricted_topic
from products.personal_ai.history import stable_window_start
from products.personal_ai.prompts import build_system_prompt

logger = logging.getLogger("nexaro.chat")

HISTORY_LIMIT = 12
# Conversaciones con modelo fijado por el router (ADR-0047). Acotado: las más antiguas se olvidan
# y su siguiente turno vuelve a elegir.
ROUTER_PIN_LIMIT = 2048
PINNED_REASON = "Modelo fijado para esta conversación (aprovecha la caché del modelo)."
GENERALIST_REASON = "Cambio a un modelo general: la conversación ya no es solo de código."
# Familias que el router solo usa para código (ADR-0047, revisión B1): fijadas, responderían
# también lo que no es código, y lo hacen mal (bucles y repeticiones medidos el 2026-12-06).
_CODING_ONLY_FAMILIES = frozenset(DEFAULT_PREFERENCES["coding"]) - {
    family
    for task, families in DEFAULT_PREFERENCES.items()
    if task != "coding"
    for family in families
}


def _coding_specialist(model: str) -> bool:
    return model.lower().split(":", 1)[0] in _CODING_ONLY_FAMILIES


MAX_TITLE_CHARS = 120  # título propio de una conversación
AUTO_MODEL = "auto"  # modelo configurado con sus rutas de respaldo (sin modelo fijado)
DOCUMENT_FRAGMENTS = 4  # fragmentos que se pasan al modelo cuando el usuario activa documentos
SHORT_QUERY_CHARS = 80
_CODE_HINTS = re.compile(
    r"```|\b(c[oó]digo|funci[oó]n|programa|script|clase|bug|error|python|javascript|"
    r"typescript|java|sql|html|css|docker|regex|algoritmo|implementa|refactoriza)\b",
    re.IGNORECASE,
)


def classify_query(message: str) -> str:
    """«code» (respuestas largas), «short» (saludos y preguntas breves) o «default»."""
    if _CODE_HINTS.search(message):
        return "code"
    return "short" if len(message.strip()) <= SHORT_QUERY_CHARS else "default"


def _source(hit: docs.Hit) -> dict[str, Any]:
    return {
        "document_id": hit.document_id,
        "title": hit.title,
        "ordinal": hit.ordinal,
        "snippet": hit.snippet,
        "score": hit.score,
    }


def _output_class(message: str, agent: str) -> str:
    """El tutor (y los agentes sin respuestas largas de código) dan pistas, no programas
    enteros: nunca usan el tope largo de «code». En una CPU sin GPU, además, menos tokens de
    salida son respuestas antes."""
    category = classify_query(message)
    if category == "code" and not get_agent(agent).long_code_answers:
        return "default"
    return category


def _effective_model(
    requested: str | None, stored: str | None, agent_model: str | None = None
) -> str | None:
    """Modelo fijado para este turno: el pedido ahora; si no, el de la conversación; si no, el
    del agente. `auto` (o nada) deja que el gateway use el configurado con sus respaldos."""
    choice = next((m for m in (requested, stored, agent_model) if m is not None), None)
    return None if choice in (None, AUTO_MODEL) else choice


def _is_restricted(message: str) -> bool:
    """Preguntas sobre el modelo o la infraestructura interna: no llegan al proveedor."""
    category = restricted_topic(message)
    if category is not None:
        # Solo la categoría: el texto del usuario no se escribe en los logs.
        logger.info("chat blocked category=%s", category)
    return category is not None


async def _refusal_events() -> AsyncIterator[dict[str, Any]]:
    """Mismo contrato de eventos que una respuesta del modelo: token y done."""
    yield {"event": "token", "content": REFUSAL}
    yield {"event": "done", "truncated": False, "metrics": None}


class ConversationNotFoundError(Exception):
    """No existe o no es del usuario: los dos casos son indistinguibles hacia fuera (404)."""


def get_conversation_for_user(
    db: sqlite3.Connection,
    conversation_id: str,
    user_id: str,
    *,
    organization_id: str | None = None,
    same_origin: bool = False,
) -> sqlite3.Row:
    """Única puerta de acceso a una conversación por id: el propietario va en el mismo WHERE,
    nunca se lee la fila global para comprobarlo después. `user_id` sale siempre de la identidad
    autenticada (sesión o clave), jamás de la petición.

    - `organization_id` None y `same_origin` False: cualquier conversación propia (chat web).
    - `organization_id` dado: solo las creadas con claves de esa organización (API pública).
    - `same_origin` True: el origen debe coincidir exactamente (NULL = chat web), para continuar
      una conversación sin mezclar la web con la API.

    Lanza ConversationNotFoundError si no existe o es de otro usuario."""
    if not user_id:
        raise ConversationNotFoundError
    row: sqlite3.Row | None
    if same_origin:
        row = db.execute(
            "SELECT id, created_at, title, model FROM conversations"
            " WHERE id = ? AND user_id = ? AND organization_id IS ?",
            (conversation_id, user_id, organization_id),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT id, created_at, title, model FROM conversations"
            " WHERE id = ? AND user_id = ? AND (? IS NULL OR organization_id = ?)",
            (conversation_id, user_id, organization_id, organization_id),
        ).fetchone()
    if row is None:
        raise ConversationNotFoundError
    return row


def _files_note(files: str) -> str:
    return f"\n[Adjuntos de este mensaje: {files}]"


@dataclass(frozen=True)
class ChatOutcome:
    conversation_id: str
    answer: str
    sources: list[dict[str, Any]] | None = None  # None: no se consultaron documentos
    attachments: list[dict[str, Any]] | None = None  # None: mensaje sin adjuntos
    routing: dict[str, Any] | None = None  # None: no se usó NEXARO Router (ADR-0032)


@dataclass(frozen=True)
class _Turn:
    """Un turno abierto: el historial enviado al modelo y lo que hay que deshacer si falla."""

    history: list[ChatMessage]
    user_message_id: int
    created_conversation: bool
    model: str | None = None  # modelo guardado en la conversación (None: automático)
    project: dict[str, Any] | None = None  # proyecto de la conversación (ADR-0027)


class PersonalAIService:
    def __init__(
        self,
        database: Database,
        provider: ChatProvider,
        model: str,
        *,
        output_tokens: dict[str, int] | None = None,
        history_max_chars: int | None = None,
        input_max_chars: int = 32_000,
        attachment_max_chars: int = 12_000,
        router_overrides: Mapping[str, str] | None = None,
    ) -> None:
        self._database = database
        self._provider = provider
        self._model = model
        self._output_tokens = output_tokens or {}
        self._history_max_chars = history_max_chars
        self._input_max_chars = input_max_chars
        self._attachment_max_chars = attachment_max_chars
        self._router_overrides = dict(router_overrides or {})
        # conversación -> modelo elegido por el router en su primer turno (en memoria, ADR-0047)
        self._router_pins: OrderedDict[str, str] = OrderedDict()

    @property
    def model(self) -> str:
        return self._model

    @property
    def router_overrides(self) -> dict[str, str]:
        return dict(self._router_overrides)

    async def chat(
        self,
        user_id: str,
        message: str,
        conversation_id: str | None,
        *,
        organization_id: str | None = None,
        api_key_id: str | None = None,
        document_organization_id: str | None = None,
        agent: str = "general",
        model: str | None = None,
        profile: AgentProfile | None = None,
        project_id: str | None = None,
        attachments: list[att.Attachment] | None = None,
        temperature: float | None = None,
    ) -> ChatOutcome:
        profile = profile or AgentProfile(agent, agent, "", get_agent(agent).tools, None)
        agent = profile.base_agent
        record = profile.record_id
        if _is_restricted(message):
            refused_id = await asyncio.to_thread(
                self._record_refusal, user_id, message, conversation_id, organization_id, record
            )
            return ChatOutcome(refused_id, REFUSAL)
        hits = await asyncio.to_thread(self._retrieve, document_organization_id, message)
        conv_id, turn = await asyncio.to_thread(
            self._begin_turn, user_id, message, conversation_id, organization_id, project_id
        )
        try:
            request, summary = await asyncio.to_thread(
                self._build_request,
                user_id,
                message,
                turn.history,
                organization_id,
                api_key_id,
                hits,
                agent,
                profile.instructions,
                turn.project,
                attachments,
            )
        except PolicyError:
            await asyncio.to_thread(self._discard_turn, conv_id, turn)
            raise
        override, routing = await self._resolve_model(
            _effective_model(model, turn.model, profile.model), message, conv_id
        )
        request = request.model_copy(
            update={"model_override": override, "temperature": temperature}
        )
        if summary is not None:
            await asyncio.to_thread(self._link_attachments, turn.user_message_id, summary)
        try:
            result = await self._provider.complete(request)
        except BaseException:
            # Sin respuesta no queda un mensaje del usuario huérfano en la conversación.
            self._discard_turn(conv_id, turn)
            raise

        answer = result.content
        if inspect_output(answer).decision == "block":
            answer = OUTPUT_BLOCK_MESSAGE
        await asyncio.to_thread(self._save_answer, conv_id, answer, record, model)
        sources = None if hits is None else [_source(h) for h in hits]
        return ChatOutcome(conv_id, answer, sources, summary, routing)

    async def open_stream(
        self,
        user_id: str,
        message: str,
        conversation_id: str | None,
        *,
        organization_id: str | None = None,
        api_key_id: str | None = None,
        document_organization_id: str | None = None,
        agent: str = "general",
        model: str | None = None,
        profile: AgentProfile | None = None,
        project_id: str | None = None,
        attachments: list[att.Attachment] | None = None,
        temperature: float | None = None,
    ) -> tuple[str, AsyncIterator[dict[str, Any]]]:
        """Prepara el turno (lanza ConversationNotFoundError antes de emitir nada) y devuelve
        el id de la conversación y el flujo de eventos: [sources], token*, done o error."""
        profile = profile or AgentProfile(agent, agent, "", get_agent(agent).tools, None)
        agent = profile.base_agent
        record = profile.record_id
        if _is_restricted(message):
            # La propiedad se comprueba antes de devolver el flujo: 404 sin emitir nada.
            refused_id = await asyncio.to_thread(
                self._record_refusal, user_id, message, conversation_id, organization_id, record
            )
            return refused_id, _refusal_events()
        hits = await asyncio.to_thread(self._retrieve, document_organization_id, message)
        conv_id, turn = await asyncio.to_thread(
            self._begin_turn, user_id, message, conversation_id, organization_id, project_id
        )
        try:
            request, summary = await asyncio.to_thread(
                self._build_request,
                user_id,
                message,
                turn.history,
                organization_id,
                api_key_id,
                hits,
                agent,
                profile.instructions,
                turn.project,
                attachments,
            )
        except PolicyError:
            await asyncio.to_thread(self._discard_turn, conv_id, turn)
            raise
        override, routing = await self._resolve_model(
            _effective_model(model, turn.model, profile.model), message, conv_id
        )
        request = request.model_copy(
            update={"model_override": override, "temperature": temperature}
        )
        if summary is not None:
            await asyncio.to_thread(self._link_attachments, turn.user_message_id, summary)
        sources = None if hits is None else [_source(h) for h in hits]
        return conv_id, self._events(
            conv_id, request, turn, sources, record, model, summary, routing
        )

    async def _resolve_model(
        self, choice: str | None, message: str, conversation_id: str | None = None
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Modelo fijado para el turno y, con «router», qué eligió NEXARO Router y por qué.
        El router solo elige entre los modelos instalados; si no encuentra uno preferido (o el
        proveedor no lista modelos), devuelve None: modelo configurado con sus respaldos.

        ADR-0047: la conversación conserva el modelo que el router eligió en su primer turno
        mientras siga instalado: cambiar de modelo a mitad de conversación obliga al proveedor a
        releer todo el historial (cada modelo tiene su propia caché de prompt). Excepción
        (revisión B1): si era un especialista de código y llega un mensaje que no es de código,
        pasa una vez al modelo general y fija ese."""
        if choice != ROUTER_MODEL:
            return choice, None
        lister = getattr(self._provider, "available_models", None)
        info: dict[str, Any] = await lister() if lister is not None else {}
        installed = info.get("models", []) if info.get("available") else []
        routing = select_model(message, installed, self._router_overrides)
        pinned_now = False
        if conversation_id is not None:
            pinned = self._router_pins.get(conversation_id)
            if pinned is not None and model_installed(pinned, installed):
                if (
                    _coding_specialist(pinned)
                    and routing.task != "coding"
                    and routing.model is not None
                    and not _coding_specialist(routing.model)
                ):
                    # Una sola vez: del especialista de código al modelo general, que se fija.
                    self._pin(conversation_id, routing.model)
                    routing = Routing(routing.task, routing.model, GENERALIST_REASON)
                else:
                    self._router_pins.move_to_end(conversation_id)
                    routing = Routing(routing.task, pinned, PINNED_REASON)
                    pinned_now = True
            elif routing.model is not None:
                self._pin(conversation_id, routing.model)
        view = routing.to_dict(self._model)
        if pinned_now:
            view["pinned"] = True  # campo aditivo: solo cuando se reutiliza el modelo fijado
        return routing.model, view

    def _pin(self, conversation_id: str, model: str) -> None:
        self._router_pins[conversation_id] = model
        self._router_pins.move_to_end(conversation_id)
        while len(self._router_pins) > ROUTER_PIN_LIMIT:
            self._router_pins.popitem(last=False)

    def _build_request(
        self,
        user_id: str,
        message: str,
        history: list[ChatMessage],
        organization_id: str | None,
        api_key_id: str | None,
        hits: list[docs.Hit] | None = None,
        agent: str = "general",
        instructions: str = "",
        project: dict[str, Any] | None = None,
        attachments: list[att.Attachment] | None = None,
    ) -> tuple[CompletionRequest, list[dict[str, Any]] | None]:
        """`hits` None: documentos desactivados. Lista (aunque vacía): activados. Los fragmentos
        y los adjuntos solo viajan al modelo en este mensaje; en la base se guarda el texto tal
        cual lo escribió el usuario y, aparte, las referencias a sus archivos (ADR-0030).
        Devuelve también el resumen de adjuntos (None si no hay)."""
        system = build_system_prompt(agent, instructions, project)
        content = message
        if hits is not None:
            if hits:
                system += docs.DOCUMENT_RULES
                content = f"{docs.build_context(hits)}\n\nPregunta: {message}"
            else:
                system += docs.NO_FRAGMENTS_RULES
        summary = None
        if attachments:
            system += att.ATTACHMENT_RULES
            # Lo que quede hasta el límite de entrada del gateway, con margen para las etiquetas.
            used = len(system) + len(content) + sum(len(m.content) for m in history)
            budget = min(self._attachment_max_chars, self._input_max_chars - used - 400)
            block, summary = att.build_context(attachments, budget)
            if block:
                # Inspecciona exactamente el texto incluido en el prompt, no los sufijos
                # recortados ni los archivos que no caben en el contexto.
                inspection = inspect_prompt(block, source="attachment")
                if inspection.decision == "block":
                    raise PolicyError(
                        "Adjunto bloqueado por NEXARO SENTINEL: contiene instrucciones "
                        "potencialmente maliciosas en el texto enviado al modelo."
                    )
                content = f"{block}\n\nMensaje del usuario: {content}"
        request = CompletionRequest(
            model=self._model,
            messages=[
                ChatMessage(role="system", content=system),
                *history,
                ChatMessage(role="user", content=content),
            ],
            max_output_tokens=self._output_tokens.get(_output_class(message, agent)),
            user_id=user_id,
            organization_id=organization_id,
            api_key_id=api_key_id,
            experience="api" if api_key_id else "chat",  # ADR-0029
            agent=agent,
            project_id=project["id"] if project else None,
        )
        return request, summary

    def _link_attachments(self, message_id: int, summary: list[dict[str, Any]]) -> None:
        """Referencias del mensaje a sus archivos (sin copiar nada de `files`). Si el turno se
        deshace, se borran en cascada con el mensaje."""
        with self._database.connect() as db:
            db.executemany(
                "INSERT INTO message_files (message_id, position, file_id, included, sent_chars,"
                " note) VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (message_id, i, a["file_id"], int(a["included"]), a["chars"], a["note"])
                    for i, a in enumerate(summary)
                ],
            )

    def _retrieve(self, organization_id: str | None, message: str) -> list[docs.Hit] | None:
        """Lectura previa al turno: si falla no queda nada que deshacer. El permiso sobre la
        organización lo comprueba el router; aquí solo se busca."""
        if organization_id is None:
            return None
        with self._database.connect() as db:
            return docs.search(db, organization_id, message, DOCUMENT_FRAGMENTS)

    def _begin_turn(
        self,
        user_id: str,
        message: str,
        conversation_id: str | None,
        organization_id: str | None,
        project_id: str | None = None,
    ) -> tuple[str, _Turn]:
        with self._database.connect() as db:
            conversation_id, created = self._claim_conversation(
                db, user_id, conversation_id, organization_id, project_id
            )
            project = projects.project_for_conversation(db, user_id, conversation_id)
            stored = db.execute(
                "SELECT model FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            history = self._recent_history(db, conversation_id, self._history_max_chars)
            cursor = db.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (?, 'user', ?)",
                (conversation_id, message),
            )
            user_message_id = int(cursor.lastrowid or 0)
        return conversation_id, _Turn(
            history, user_message_id, created, stored["model"] if stored else None, project
        )

    def _record_refusal(
        self,
        user_id: str,
        message: str,
        conversation_id: str | None,
        organization_id: str | None,
        agent: str,
    ) -> str:
        """Turno bloqueado: se guarda como cualquier otro (pregunta y respuesta) sin consultar al
        modelo. La propiedad de la conversación se comprueba igual que en un turno normal (un id
        desconocido o ajeno da ConversationNotFoundError y no crea nada). Devuelve el id."""
        with self._database.connect() as db:
            conversation_id, _ = self._claim_conversation(
                db, user_id, conversation_id, organization_id
            )
            db.executemany(
                "INSERT INTO messages (conversation_id, role, content, agent) VALUES (?, ?, ?, ?)",
                [
                    (conversation_id, "user", message, None),
                    (conversation_id, "assistant", REFUSAL, agent),
                ],
            )
        return conversation_id

    def _save_answer(
        self, conversation_id: str, content: str, agent: str, model: str | None = None
    ) -> None:
        """Guarda la respuesta. Una elección explícita de modelo solo se recuerda en la
        conversación cuando ha producido respuesta: un modelo que falla no queda fijado."""
        with self._database.connect() as db:
            db.execute(
                "INSERT INTO messages (conversation_id, role, content, agent)"
                " VALUES (?, 'assistant', ?, ?)",
                (conversation_id, content, agent),
            )
            if model is not None:
                db.execute(
                    "UPDATE conversations SET model = ? WHERE id = ?",
                    (None if model == AUTO_MODEL else model, conversation_id),
                )

    def _discard_turn(self, conversation_id: str, turn: _Turn) -> None:
        """Deshace un turno que no produjo respuesta: quita su mensaje de usuario y, si la
        conversación se creó en este turno y quedó vacía, la conversación. Escritura breve y
        síncrona: vale también cuando la tarea se está cancelando."""
        with self._database.connect() as db:
            db.execute("DELETE FROM messages WHERE id = ?", (turn.user_message_id,))
            if turn.created_conversation:
                db.execute(
                    "DELETE FROM conversations WHERE id = ? AND NOT EXISTS"
                    " (SELECT 1 FROM messages WHERE conversation_id = ?)",
                    (conversation_id, conversation_id),
                )

    async def _events(
        self,
        conversation_id: str,
        request: CompletionRequest,
        turn: _Turn,
        sources: list[dict[str, Any]] | None = None,
        agent: str = "general",
        model: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
        routing: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        safe_parts: list[str] = []
        pending = ""
        pending_chunks: list[str] = []
        completed = False
        cancelled = False
        blocked = False
        metrics = None
        try:
            if routing is not None:
                yield {"event": "routing", "routing": routing}
            if attachments is not None:
                yield {"event": "attachments", "attachments": attachments}
            if sources is not None:
                yield {"event": "sources", "sources": sources}
            async for chunk in stream_completion(self._provider, request):
                if chunk.content and not blocked:
                    pending += chunk.content
                    pending_chunks.append(chunk.content)
                    # Se retienen los últimos caracteres para inspeccionar credenciales completas
                    # antes de enviarlas. Los patrones de salida tienen una longitud acotada.
                    if inspect_output(pending).decision == "block":
                        blocked = True
                        pending = ""
                        pending_chunks.clear()
                    elif len(pending) > OUTPUT_GUARD_HOLDBACK_CHARS:
                        flush_length = len(pending) - OUTPUT_GUARD_HOLDBACK_CHARS
                        safe_prefix = pending[:flush_length]
                        safe_parts.append(safe_prefix)
                        yield {"event": "token", "content": safe_prefix}
                        pending = pending[flush_length:]
                        pending_chunks = [pending]
                if chunk.done:
                    completed = True
                    metrics = chunk.metrics
            if completed:
                if blocked or inspect_output(pending).decision == "block":
                    blocked = True
                    safe_parts.append(OUTPUT_BLOCK_MESSAGE)
                    yield {"event": "token", "content": OUTPUT_BLOCK_MESSAGE}
                else:
                    # Conserva los fragmentos originales en respuestas cortas, y el resto
                    # después de haber inspeccionado el buffer retenido.
                    for piece in pending_chunks:
                        safe_parts.append(piece)
                        yield {"event": "token", "content": piece}
                yield {
                    "event": "done",
                    "truncated": bool(metrics and metrics.done_reason == "length"),
                    "metrics": metrics.model_dump() if metrics else None,
                }
                if metrics:
                    logger.info(
                        "chat model=%s ttft_ms=%s load_ms=%s prompt_tokens=%s"
                        " prompt_cached_tokens=%s prompt_eval_ms=%s tokens=%s tps=%s total_ms=%s",
                        request.model_override or self._model,
                        metrics.ttft_ms,
                        metrics.load_ms,
                        metrics.prompt_tokens,
                        metrics.prompt_cached_tokens,
                        metrics.prompt_eval_ms,
                        metrics.tokens,
                        metrics.tokens_per_second,
                        metrics.total_ms,
                    )
            else:
                yield {
                    "event": "error",
                    "code": "incomplete_response",
                    "message": "El modelo cortó la respuesta antes de terminar. Reinténtalo.",
                }
        except (asyncio.CancelledError, GeneratorExit):
            cancelled = True
            raise
        except (PolicyError, ProviderError) as exc:
            info = describe_error(exc)
            yield {"event": "error", "code": info.code, "message": info.message}
        finally:
            # Solo se persiste texto que ya pasó el control de salida y pudo enviarse al cliente.
            if safe_parts and (completed or cancelled):
                self._save_answer(conversation_id, "".join(safe_parts), agent, model)
            else:
                self._discard_turn(conversation_id, turn)

    @staticmethod
    def _claim_conversation(
        db: sqlite3.Connection,
        user_id: str,
        conversation_id: str | None,
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> tuple[str, bool]:
        """Devuelve (id, creada). Sin `conversation_id` se crea una nueva con id del servidor y
        propietario = usuario autenticado. Con `conversation_id` solo se continúa una propia y del
        mismo origen (las creadas con una clave de API quedan marcadas con la organización de la
        clave). Un id desconocido NO crea nada: no existir, ser de otro usuario o de otro origen
        dan la misma respuesta (no se revela si existe ni se aceptan ids elegidos por el cliente).
        """
        if conversation_id is None:
            # Un proyecto ajeno o inexistente da 404, igual que una conversación ajena. Las
            # conversaciones de claves de API (organization_id) no entran en proyectos.
            if project_id is not None:
                if organization_id is not None:
                    raise ConversationNotFoundError(project_id)
                try:
                    projects.get_project(db, user_id, project_id)
                except projects.ProjectNotFoundError:
                    raise ConversationNotFoundError(project_id) from None
            conversation_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO conversations (id, user_id, organization_id, project_id) "
                "VALUES (?, ?, ?, ?)",
                (conversation_id, user_id, organization_id, project_id),
            )
            return conversation_id, True

        get_conversation_for_user(
            db, conversation_id, user_id, organization_id=organization_id, same_origin=True
        )
        return conversation_id, False

    @staticmethod
    def _recent_history(
        db: sqlite3.Connection, conversation_id: str, max_chars: int | None = None
    ) -> list[ChatMessage]:
        """Historial que se envía al modelo: como mucho HISTORY_LIMIT mensajes y `max_chars`
        caracteres, con un inicio estable entre turnos para aprovechar la caché de prompt
        (`history.stable_window_start`)."""
        # Los adjuntos de mensajes anteriores no se reenvían (su texto ocuparía el contexto en
        # cada turno): el historial solo dice qué archivos acompañaron a cada mensaje.
        files_sql = """(SELECT group_concat(COALESCE(f.name, 'archivo eliminado'), ', ')
                          FROM message_files mf LEFT JOIN files f ON f.id = mf.file_id
                         WHERE mf.message_id = m.id)"""
        # 1) Solo longitudes (sin el texto) para decidir desde qué mensaje se envía.
        sizes = db.execute(
            f"SELECT m.id, length(m.content) AS chars, {files_sql} AS files "  # noqa: S608  # nosec B608 - SQL fijo
            "FROM messages m WHERE m.conversation_id = ? ORDER BY m.id",
            (conversation_id,),
        ).fetchall()
        if not sizes:
            return []
        lengths = [
            int(row["chars"] or 0) + (len(_files_note(row["files"])) if row["files"] else 0)
            for row in sizes
        ]
        first = sizes[stable_window_start(lengths, HISTORY_LIMIT, max_chars)]["id"]
        # 2) El texto solo de los mensajes que se envían (acotado al último leído en 1).
        rows = db.execute(
            f"SELECT m.role, m.content, {files_sql} AS files "  # noqa: S608  # nosec B608 - SQL fijo
            "FROM messages m WHERE m.conversation_id = ? AND m.id BETWEEN ? AND ? ORDER BY m.id",
            (conversation_id, first, sizes[-1]["id"]),
        ).fetchall()
        return [
            ChatMessage(
                role=row["role"],
                content=row["content"] + (_files_note(row["files"]) if row["files"] else ""),
            )
            for row in rows
        ]

    def list_conversations(
        self, user_id: str, limit: int | None = None, organization_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Con `organization_id`, solo las creadas mediante claves de esa organización."""
        with self._database.connect() as db:
            rows = db.execute(
                """
                SELECT
                    c.id,
                    c.created_at,
                    c.model,
                    COUNT(m.id) AS message_count,
                    MAX(m.created_at) AS last_activity,
                    COALESCE(c.title, (SELECT content FROM messages
                      WHERE conversation_id = c.id AND role = 'user'
                      ORDER BY id ASC LIMIT 1)) AS title,
                    (SELECT content FROM messages
                      WHERE conversation_id = c.id
                      ORDER BY id DESC LIMIT 1) AS preview
                FROM conversations c
                LEFT JOIN messages m ON m.conversation_id = c.id
                WHERE c.user_id = ? AND (? IS NULL OR c.organization_id = ?)
                GROUP BY c.id
                ORDER BY COALESCE(MAX(m.created_at), c.created_at) DESC,
                         COALESCE(MAX(m.id), 0) DESC
                LIMIT ?
                """,
                (
                    user_id,
                    organization_id,
                    organization_id,
                    -1 if limit is None else limit,
                ),  # LIMIT -1 = sin límite en SQLite
            ).fetchall()
        return [dict(row) for row in rows]

    def activity(self, user_id: str, days: int = 14, recent: int = 5) -> dict[str, Any]:
        """Resumen de actividad del usuario: totales, mensajes por día y últimas conversaciones."""
        window = last_days(days)
        with self._database.connect() as db:
            totals = db.execute(
                """
                SELECT (SELECT COUNT(*) FROM conversations WHERE user_id = ?) AS conversations,
                       COUNT(m.id) AS messages, MAX(m.created_at) AS last_activity
                FROM messages m JOIN conversations c ON c.id = m.conversation_id
                WHERE c.user_id = ?
                """,
                (user_id, user_id),
            ).fetchone()
            per_day = db.execute(
                """
                SELECT date(m.created_at) AS day, COUNT(*) AS messages
                FROM messages m JOIN conversations c ON c.id = m.conversation_id
                WHERE c.user_id = ? AND date(m.created_at) >= ?
                GROUP BY day
                """,
                (user_id, window[0]),
            ).fetchall()
        return {
            "conversations": int(totals["conversations"]),
            "messages": int(totals["messages"]),
            "last_activity": totals["last_activity"],
            "daily": fill_days(window, {r["day"]: int(r["messages"]) for r in per_day}, "messages"),
            "recent": self.list_conversations(user_id, limit=recent),
        }

    def get_conversation(
        self, user_id: str, conversation_id: str, organization_id: str | None = None
    ) -> dict[str, Any]:
        with self._database.connect() as db:
            conversation = get_conversation_for_user(
                db, conversation_id, user_id, organization_id=organization_id
            )
            # Mensajes solo después de comprobar la propiedad de la conversación.
            rows = db.execute(
                """
                SELECT id, role, content, agent, created_at FROM messages
                WHERE conversation_id = ? ORDER BY id ASC
                """,
                (conversation_id,),
            ).fetchall()

            # Proyecto de la conversación (ADR-0027): id, nombre y si tiene instrucciones.
            project = projects.message_context(db, user_id, conversation_id)["project"]
            # Adjuntos de todos los mensajes en una sola consulta (ADR-0030). Los metadatos salen
            # de `files`; si el archivo se borró, `file_id` y `name` vienen a None.
            linked = db.execute(
                """
                SELECT mf.message_id, mf.position, mf.file_id, mf.included, mf.sent_chars,
                       mf.note, f.name, f.mime_type, f.kind, f.size_bytes
                FROM message_files mf
                JOIN messages m ON m.id = mf.message_id
                LEFT JOIN files f ON f.id = mf.file_id
                WHERE m.conversation_id = ?
                ORDER BY mf.message_id, mf.position
                """,
                (conversation_id,),
            ).fetchall()
        by_message: dict[int, list[dict[str, Any]]] = {}
        for item in linked:
            by_message.setdefault(item["message_id"], []).append(
                {
                    "file_id": item["file_id"],
                    "name": item["name"],
                    "mime_type": item["mime_type"],
                    "kind": item["kind"],
                    "size_bytes": item["size_bytes"],
                    "included": bool(item["included"]),
                    "chars": item["sent_chars"],
                    "note": item["note"],
                }
            )
        return {
            "conversation": {**dict(conversation), "project": project},
            "messages": [{**dict(r), "attachments": by_message.get(r["id"], [])} for r in rows],
        }

    def rename_conversation(self, user_id: str, conversation_id: str, title: str) -> str:
        """Pone un título propio a una conversación del usuario y devuelve el título guardado.
        Misma respuesta (no encontrada) si no existe o es de otro usuario."""
        clean = " ".join(title.split())
        if not clean:
            raise ValueError("El título no puede estar vacío")
        if len(clean) > MAX_TITLE_CHARS:
            raise ValueError(f"El título no puede superar {MAX_TITLE_CHARS} caracteres")
        with self._database.connect() as db:
            begin_write(db)
            updated = db.execute(
                "UPDATE conversations SET title = ? WHERE id = ? AND user_id = ?",
                (clean, conversation_id, user_id),
            )
            if updated.rowcount == 0:
                raise ConversationNotFoundError
        return clean

    def delete_conversation(self, user_id: str, conversation_id: str) -> None:
        """Borra una conversación propia y todos sus mensajes. Misma respuesta (no encontrada)
        si no existe o es de otro usuario."""
        with self._database.connect() as db:
            begin_write(db)
            get_conversation_for_user(db, conversation_id, user_id)
            db.execute("DELETE FROM messages WHERE conversation_id = ?", (conversation_id,))
            db.execute(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?", (conversation_id, user_id)
            )
