"""Writing (ADR-0028): documentos propios con versiones y edición asistida.

Solo el propietario: un documento ajeno responde 404, igual que uno inexistente. La asistencia
devuelve una PROPUESTA y no guarda nada: aplicarla es una edición normal del usuario.
"""

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from nexaro_api.assist import complete_once, experience_profile, project_context
from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import (
    NaturalizeRequest,
    WritingAssistRequest,
    WritingCreateRequest,
    WritingUpdateRequest,
    WritingStyleProfileCreateRequest,
    WritingStyleProfileUpdateRequest,
)
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.personal_ai import attachments
from products.personal_ai.projects import ProjectNotFoundError
from products.writing import assist
from products.writing import documents as store
from products.writing import naturalize as nwe
from products.writing import style_profiles as style_store
from products.writing.documents import WritingNotFoundError, WritingValidationError

router = APIRouter(prefix="/api/writing", tags=["writing"])

NOT_FOUND = HTTPException(status_code=404, detail="Documento no encontrado")


def _audit(ctx: Ctx, request: Request, user: dict[str, Any], action: str, target: str) -> None:
    """Sin título ni contenido: son del usuario."""
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=user["id"],
            target_type="writing_document",
            target_id=target,
            ip=client_ip(request),
        )


@router.get("/profiles")
def list_style_profiles(user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"profiles": style_store.list_profiles(db, user["id"])}


@router.post("/profiles", status_code=201)
def create_style_profile(
    body: WritingStyleProfileCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            profile = style_store.create_profile(db, user["id"], body.model_dump())
    except style_store.StyleProfileValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    with ctx.database.connect() as db:
        record_event(
            db,
            "writing.style_profile.create",
            "success",
            actor_user_id=user["id"],
            target_type="writing_style_profile",
            target_id=profile["id"],
            ip=client_ip(request),
        )
    return profile


@router.patch("/profiles/{profile_id}")
def update_style_profile(
    profile_id: str,
    body: WritingStyleProfileUpdateRequest,
    request: Request,
    user: CurrentUser,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            profile = style_store.update_profile(
                db, user["id"], profile_id, body.model_dump(exclude_unset=True)
            )
    except style_store.StyleProfileNotFoundError:
        raise HTTPException(status_code=404, detail="Perfil de estilo no encontrado") from None
    except style_store.StyleProfileValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    with ctx.database.connect() as db:
        record_event(
            db,
            "writing.style_profile.update",
            "success",
            actor_user_id=user["id"],
            target_type="writing_style_profile",
            target_id=profile_id,
            ip=client_ip(request),
        )
    return profile


@router.delete("/profiles/{profile_id}", status_code=204)
def delete_style_profile(
    profile_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            style_store.delete_profile(db, user["id"], profile_id)
    except style_store.StyleProfileNotFoundError:
        raise HTTPException(status_code=404, detail="Perfil de estilo no encontrado") from None
    with ctx.database.connect() as db:
        record_event(
            db,
            "writing.style_profile.delete",
            "success",
            actor_user_id=user["id"],
            target_type="writing_style_profile",
            target_id=profile_id,
            ip=client_ip(request),
        )
    return Response(status_code=204)


@router.get("")
def list_documents(user: CurrentUser, ctx: Ctx, project_id: str | None = None) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"documents": store.list_documents(db, user["id"], project_id)}


@router.post("", status_code=201)
def create_document(
    body: WritingCreateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            document = store.create_document(db, user["id"], body.model_dump())
    except WritingNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except WritingValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit(ctx, request, user, "writing.create", document["id"])
    return document


@router.get("/{document_id}")
def get_document(document_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return store.get_document(db, user["id"], document_id)
    except WritingNotFoundError:
        raise NOT_FOUND from None


@router.patch("/{document_id}")
def update_document(
    document_id: str, body: WritingUpdateRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return store.update_document(
                db, user["id"], document_id, body.model_dump(exclude_unset=True)
            )
    except WritingNotFoundError:
        raise NOT_FOUND from None
    except WritingValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, request: Request, user: CurrentUser, ctx: Ctx) -> Response:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            store.delete_document(db, user["id"], document_id)
    except WritingNotFoundError:
        raise NOT_FOUND from None
    _audit(ctx, request, user, "writing.delete", document_id)
    return Response(status_code=204)


@router.get("/{document_id}/versions")
def list_versions(document_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return {"versions": store.list_versions(db, user["id"], document_id)}
    except WritingNotFoundError:
        raise NOT_FOUND from None


@router.post("/{document_id}/versions/{version}/restore")
def restore_version(
    document_id: str, version: int, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            return store.restore_version(db, user["id"], document_id, version)
    except WritingNotFoundError:
        raise HTTPException(status_code=404, detail="Versión no encontrada") from None


@router.post("/{document_id}/assist")
async def assist_document(
    document_id: str, body: WritingAssistRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """Propuesta para el texto enviado (selección o documento). No se guarda nada."""
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            document = store.get_document(db, user["id"], document_id)
            project = project_context(db, user["id"], document["project_id"])
            profile = experience_profile(db, user["id"], project, "productivity")
        task = assist.build_task(body.action, tone=body.tone, instruction=body.instruction)
        message = assist.build_user_message(task, body.text, document["kind"])
    except WritingNotFoundError:
        raise NOT_FOUND from None
    except assist.AssistValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    result = await complete_once(
        ctx,
        user,
        rules=assist.WRITING_RULES,
        message=message,
        screened=body.instruction or "",
        experience="writing",
        model=body.model or (project or {}).get("model"),
        profile=profile,
        project=project,
    )
    return {"proposal": result["text"], "refused": result["refused"], "action": body.action}


def _voice_samples(ctx: Ctx, user_id: str, file_ids: list[str]) -> list[str]:
    """Texto de los archivos PROPIOS elegidos como muestra de estilo, acotado en total."""
    with ctx.database.connect() as db:
        loaded = attachments.load_attachments(db, user_id, file_ids)
    samples: list[str] = []
    budget = nwe.MAX_SAMPLE_CHARS
    for item in loaded:
        if item.text and budget > 0:
            samples.append(item.text[:budget])
            budget -= len(samples[-1])
    if not samples:
        raise nwe.NaturalizeValidationError(
            "Las muestras elegidas no tienen texto legible. Elige otros archivos."
        )
    return samples


@router.post("/naturalize")
async def naturalize(
    body: NaturalizeRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    """NEXARO Natural Writing Engine (ADR-0034): análisis, reescritura y comprobación de que no
    cambian cifras, fechas, enlaces, citas ni nombres. Devuelve una propuesta; no guarda nada."""
    validate_origin(request, ctx)
    started = time.perf_counter()
    try:
        with ctx.database.connect() as db:
            project = project_context(db, user["id"], body.project_id)
            profile = experience_profile(db, user["id"], project, "productivity")
            style_profile = (
                style_store.get_profile(db, user["id"], body.style_profile_id)
                if body.style_profile_id
                else None
            )
        samples = None
        if body.mode == "personal_voice" and body.sample_file_ids:
            samples = await asyncio.to_thread(_voice_samples, ctx, user["id"], body.sample_file_ids)
        before = nwe.analyze(body.text, body.kind)
        rules = nwe.build_rules(
            body.mode,
            body.edit_level,
            body.tone,
            body.language,
            style_profile["instructions"] if style_profile else None,
        )
        message = nwe.build_message(body.text, body.kind, before["detected_patterns"], samples)
    except ProjectNotFoundError:
        raise HTTPException(status_code=404, detail="Proyecto no encontrado") from None
    except style_store.StyleProfileNotFoundError:
        raise HTTPException(status_code=404, detail="Perfil de estilo no encontrado") from None
    except attachments.AttachmentNotFoundError:
        raise HTTPException(status_code=404, detail="Archivo no encontrado") from None
    except nwe.NaturalizeValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    result = await complete_once(
        ctx,
        user,
        rules=rules,
        message=message,
        screened="",  # el texto son datos del usuario, no una pregunta al asistente
        experience="writing",
        model=body.model or (project or {}).get("model"),
        profile=profile,
        project=project,
        temperature=body.temperature,
        task="writing",
    )
    elapsed = round((time.perf_counter() - started) * 1000)
    if result["refused"]:
        return {"refused": True, "message": result["text"], "processing_time_ms": elapsed}
    rewritten = nwe.strip_wrapping(result["text"])
    after = nwe.analyze(rewritten, body.kind) if body.analysis else None
    resolved: list[dict[str, Any]] = []
    if after is not None:
        remaining = {p["excerpt"].lower() for p in after["detected_patterns"]}
        resolved = [p for p in before["detected_patterns"] if p["excerpt"].lower() not in remaining]
    return {
        "refused": False,
        "original_text": body.text,
        "rewritten_text": rewritten,
        "analysis": {"original": before, "rewritten": after, "resolved": resolved}
        if after is not None
        else None,
        "fidelity": nwe.fidelity(body.text, rewritten),
        "changes": nwe.diff(body.text, rewritten),
        "truncated": result["truncated"],
        "model_used": result["model"],
        "routing": result["routing"],
        "prompt_version": nwe.PROMPT_VERSION,
        "style_profile": {"id": style_profile["id"], "name": style_profile["name"]}
        if style_profile
        else None,
        "processing_time_ms": elapsed,
    }
