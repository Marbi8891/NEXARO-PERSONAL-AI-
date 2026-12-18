"""Documentos de una organización: carga de texto, búsqueda y preguntas con fuentes (ADR-0012)."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.schemas import ChatMessage, CompletionRequest
from nexaro_api.assist import ai_http_error
from nexaro_api.deps import (
    Ctx,
    OrgAccess,
    acquire_generation,
    client_ip,
    require_permission,
    validate_origin,
)
from nexaro_api.schemas import DocumentAskRequest, DocumentCreateRequest
from nexaro_core import files
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from nexaro_core.security.prompt_injection import (
    OUTPUT_BLOCK_MESSAGE,
    inspect_output,
    inspect_prompt,
)
from products.personal_ai import attachments, pdf
from products.personal_ai import documents as docs
from products.personal_ai.guard import REFUSAL, restricted_topic
from products.personal_ai.prompts import build_system_prompt

router = APIRouter(prefix="/api/organizations/{organization_id}/documents", tags=["documents"])

CanRead = Annotated[OrgAccess, Depends(require_permission("documents:read"))]
CanWrite = Annotated[OrgAccess, Depends(require_permission("documents:write"))]
TOP_FRAGMENTS = 4
NO_ANSWER = "No he encontrado información sobre eso en los documentos de la organización."
_ERRORS = {
    docs.EmptyDocumentError: 422,
    docs.DocumentTooLargeError: 413,
    docs.DocumentLimitError: 409,
    docs.DuplicateDocumentError: 409,
    pdf.InvalidPdfError: 422,
    pdf.EncryptedPdfError: 422,
    pdf.NoTextError: 422,
    pdf.TooManyPagesError: 413,
}


def _hit(h: docs.Hit) -> dict[str, Any]:
    return {
        "document_id": h.document_id,
        "title": h.title,
        "ordinal": h.ordinal,
        "snippet": h.snippet,
        "score": h.score,
    }


@router.get("")
def list_all(
    organization_id: str,
    access: CanRead,
    ctx: Ctx,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {
            "documents": docs.list_documents(db, organization_id, project_id),
            "limits": {"max_chars": docs.MAX_CHARS, "max_documents": docs.MAX_DOCUMENTS},
        }


def _check_project(ctx: Ctx, access: OrgAccess, organization_id: str, project_id: str) -> None:
    """ADR-0059: solo en un proyecto propio cuya organización de documentos sea esta. Ajeno,
    inexistente o de otra organización: el mismo 404 (no se revela qué proyectos existen)."""
    with ctx.database.connect() as db:
        found = db.execute(
            "SELECT 1 FROM projects WHERE id = ? AND owner_user_id = ?"
            " AND document_organization_id = ?",
            (project_id, access.user["id"], organization_id),
        ).fetchone()
    if found is None:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado")


def _store(
    ctx: Ctx,
    request: Request,
    access: OrgAccess,
    organization_id: str,
    *,
    title: str,
    content: str,
    source: str | None,
    mime_type: str | None,
    file_id: str | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    if project_id is not None:
        _check_project(ctx, access, organization_id, project_id)
    with ctx.database.connect() as db:
        begin_write(db)
        try:
            created = docs.create_document(
                db,
                organization_id,
                access.user["id"],
                title,
                content,
                source=source,
                mime_type=mime_type,
                file_id=file_id,
                project_id=project_id,
            )
        except docs.DocumentError as exc:
            raise HTTPException(status_code=_ERRORS[type(exc)], detail=str(exc)) from exc
        record_event(
            db,
            "document.create",
            "success",
            actor_user_id=access.user["id"],
            target_type="document",
            target_id=created["id"],
            ip=client_ip(request),
            details={
                "organization": organization_id,
                "chunks": created["chunk_count"],
                **({"from_file": True} if file_id else {}),
                **({"project": project_id} if project_id else {}),
            },
        )
    return created


def _index_later(background: BackgroundTasks, ctx: Ctx, organization_id: str) -> None:
    """Índices tras responder (ADR-0058): BM25 en memoria y, si está activa, la semántica. La
    subida no espera. Las tareas en segundo plano solo corren si la respuesta sale bien; lo que
    falle del indexado semántico queda pendiente para «Indexar lo pendiente»."""
    background.add_task(ctx.personal_ai.knowledge.refresh, organization_id)


@router.post("", status_code=201)
def create(
    organization_id: str,
    body: DocumentCreateRequest,
    request: Request,
    access: CanWrite,
    ctx: Ctx,
    background: BackgroundTasks,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    _index_later(background, ctx, organization_id)
    return _store(
        ctx,
        request,
        access,
        organization_id,
        title=body.title.strip(),
        content=body.content,
        source=body.source,
        mime_type=body.mime_type,
        project_id=body.project_id,
    )


@router.post("/pdf", status_code=201)
async def create_from_pdf(
    organization_id: str,
    request: Request,
    access: CanWrite,
    ctx: Ctx,
    background: BackgroundTasks,
    title: Annotated[str, Query(min_length=1, max_length=200)],
    source: Annotated[str | None, Query(max_length=255)] = None,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """PDF con texto como cuerpo binario crudo (`Content-Type: application/pdf`). El tamaño lo
    limita `MAX_BODY_BYTES`; la extracción corre en un hilo para no bloquear el servidor."""
    validate_origin(request, ctx)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/pdf":
        raise HTTPException(status_code=415, detail="Se esperaba un PDF (application/pdf)")
    if not title.strip():
        raise HTTPException(status_code=422, detail="El título no puede estar vacío")
    data = await request.body()
    try:
        text = await asyncio.to_thread(pdf.extract_text, data)
    except docs.DocumentError as exc:
        raise HTTPException(status_code=_ERRORS[type(exc)], detail=str(exc)) from exc
    _index_later(background, ctx, organization_id)
    return await asyncio.to_thread(
        _store,
        ctx,
        request,
        access,
        organization_id,
        title=title.strip(),
        content=text,
        source=source,
        mime_type="application/pdf",
        project_id=project_id,
    )


@router.post("/from-file/{file_id}", status_code=201)
async def create_from_file(
    organization_id: str,
    file_id: str,
    request: Request,
    access: CanWrite,
    ctx: Ctx,
    background: BackgroundTasks,
    project_id: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, Any]:
    """Copia a Conocimiento el texto de un archivo propio del almacenamiento común (ADR-0030).
    Exige `documents:write` en la organización y ser el dueño del archivo (si no, 404)."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            meta, data = files.read_file(db, access.user["id"], file_id)
    except files.StoredFileNotFoundError:
        raise HTTPException(status_code=404, detail="Archivo no encontrado") from None
    try:
        text = await asyncio.to_thread(attachments.extract_text, meta["mime_type"], data)
    except docs.DocumentError as exc:
        raise HTTPException(status_code=_ERRORS[type(exc)], detail=str(exc)) from exc
    title = meta["name"].rsplit(".", 1)[0] or meta["name"]
    _index_later(background, ctx, organization_id)
    return await asyncio.to_thread(
        _store,
        ctx,
        request,
        access,
        organization_id,
        title=title[:200],
        content=text,
        source=meta["name"],
        mime_type=meta["mime_type"],
        file_id=file_id,
        project_id=project_id,
    )


@router.delete("/{document_id}", status_code=204)
def delete(
    organization_id: str,
    document_id: str,
    request: Request,
    access: CanWrite,
    ctx: Ctx,
    background: BackgroundTasks,
) -> None:
    validate_origin(request, ctx)
    _index_later(background, ctx, organization_id)  # reconstruye el BM25 sin el documento
    with ctx.database.connect() as db:
        begin_write(db)
        if not docs.delete_document(db, organization_id, document_id):
            raise HTTPException(status_code=404, detail="Documento no encontrado")
        record_event(
            db,
            "document.delete",
            "success",
            actor_user_id=access.user["id"],
            target_type="document",
            target_id=document_id,
            ip=client_ip(request),
            details={"organization": organization_id},
        )


@router.get("/search")
async def search(
    organization_id: str, access: CanRead, ctx: Ctx, q: str, limit: int = 5
) -> dict[str, Any]:
    if not q.strip() or len(q) > 500:
        raise HTTPException(status_code=422, detail="Consulta no válida")
    found = await ctx.personal_ai.knowledge.retrieve(organization_id, q, min(max(limit, 1), 20))
    # `mode`: «hybrid» o «lexical» (ADR-0058); dice cómo se buscó, nunca qué hay en el índice.
    return {"results": [_hit(h) for h in found.hits], "mode": found.mode}


@router.post("/ask")
async def ask(
    organization_id: str,
    body: DocumentAskRequest,
    request: Request,
    access: CanRead,
    ctx: Ctx,
) -> dict[str, Any]:
    """Responde con los fragmentos más relevantes como contexto. Sin fragmentos relevantes no se
    consulta al modelo: se dice que no hay información (evita respuestas inventadas)."""
    validate_origin(request, ctx)
    # La pregunta también es entrada no confiable: aplica la misma política que el chat.
    inspection = await asyncio.to_thread(inspect_prompt, body.question, source="user")
    if inspection.decision == "block":
        raise HTTPException(
            status_code=422,
            detail=(
                "Solicitud bloqueada por NEXARO SENTINEL: se ha detectado "
                "una instrucción potencialmente maliciosa."
            ),
        )
    if restricted_topic(body.question) is not None:
        return {"answer": REFUSAL, "sources": []}
    hits = (
        await ctx.personal_ai.knowledge.retrieve(organization_id, body.question, TOP_FRAGMENTS)
    ).hits
    if not hits:
        return {"answer": NO_ANSWER, "sources": []}

    system = build_system_prompt()
    system += docs.DOCUMENT_RULES
    user = f"{docs.build_context(hits)}\n\nPregunta: {body.question}"
    lease = acquire_generation(ctx, f"user:{access.user['id']}")
    try:
        result = await ctx.provider.complete(
            CompletionRequest(
                model=ctx.personal_ai.model,
                messages=[
                    ChatMessage(role="system", content=system),
                    ChatMessage(role="user", content=user),
                ],
                user_id=access.user["id"],
                organization_id=organization_id,
                experience="knowledge",  # ADR-0029
                agent="general",
            )
        )
    except PolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderError as exc:
        raise ai_http_error(exc) from exc
    finally:
        lease.release()
    answer = (
        OUTPUT_BLOCK_MESSAGE
        if inspect_output(result.content).decision == "block"
        else result.content
    )
    return {"answer": answer, "sources": [_hit(h) for h in hits]}
