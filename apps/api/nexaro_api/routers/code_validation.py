"""Code Validation Engine (ADR-0041): validar, ejecutar y autocorregir código generado.

POST lanza el trabajo y responde 202; GET consulta el estado y los logs. Todo es del usuario de la
sesión: una validación ajena responde 404, igual que una inexistente.
"""

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from nexaro_api import code_validation as jobs
from nexaro_api.deps import Ctx, CurrentUser, client_ip, validate_origin
from nexaro_api.schemas import CodeValidationRequest
from nexaro_core.audit import record_event
from products.personal_ai import org_agents
from products.personal_ai.custom_agents import AgentNotFoundError
from products.personal_ai.guard import restricted_topic
from products.personal_ai.service import ConversationNotFoundError, get_conversation_for_user

router = APIRouter(prefix="/api/code", tags=["code-validation"])

NOT_FOUND = HTTPException(status_code=404, detail="Validación no encontrada")


def _is_tutor(db: Any, user_id: str, agent: str | None) -> bool:
    """El Tutor da pistas, no soluciones (ADR-0020): nunca se le corrige el código."""
    if not agent:
        return False
    try:
        return org_agents.resolve_profile(db, user_id, agent).base_agent == "tutor"
    except AgentNotFoundError:
        return False


@router.post("/validate", status_code=202)
async def validate(
    request: Request, body: CodeValidationRequest, user: CurrentUser, ctx: Ctx
) -> JSONResponse:
    validate_origin(request, ctx)
    settings = ctx.settings
    if not settings.code_validation_enabled:
        raise HTTPException(status_code=503, detail="La validación de código está desactivada")
    key = f"user:{user['id']}"
    if ctx.chat_limiter.is_limited(key):
        raise HTTPException(
            status_code=429, detail="Demasiadas peticiones. Espera un momento.",
            headers={"Retry-After": "30"},
        )  # fmt: skip
    if user["id"] in ctx.code_jobs.users:
        raise HTTPException(
            status_code=429, detail="Ya tienes una validación en curso. Espera a que termine.",
            headers={"Retry-After": "10"},
        )  # fmt: skip
    ctx.chat_limiter.record(key)

    with ctx.database.connect() as db:
        tutor = _is_tutor(db, user["id"], body.agent)
        if body.conversation_id is not None:
            try:
                get_conversation_for_user(db, body.conversation_id, user["id"])
            except ConversationNotFoundError:
                raise HTTPException(status_code=404, detail="Conversación no encontrada") from None
            last = db.execute(
                "SELECT agent FROM messages WHERE conversation_id = ? AND role = 'assistant' "
                "ORDER BY id DESC LIMIT 1",
                (body.conversation_id,),
            ).fetchone()
            tutor = tutor or _is_tutor(db, user["id"], last["agent"] if last else None)
    # Sin autocorrección: si está desactivada, para el Tutor y si la petición toca temas que la
    # guardia no deja llegar al modelo (la validación sin IA sí se hace).
    self_correction = (
        body.self_correct
        and settings.code_self_correction_enabled
        and not tutor
        and restricted_topic(body.request) is None
    )
    # Reserva antes del primer await: evita que dos peticiones simultáneas pasen el check
    # anterior mientras resolve_model consulta los modelos disponibles.
    ctx.code_jobs.users.add(user["id"])
    try:
        model, routing = await jobs.resolve_model(ctx, body.model, body.request)

        with ctx.database.connect() as db:
            job_id = jobs.create(
                db, user["id"], body.conversation_id, body.request, self_correction, model, routing
            )
            record_event(
                db, "code.validation.create", "success", actor_user_id=user["id"],
                target_type="code_validation", target_id=job_id, ip=client_ip(request),
                details={"self_correction": self_correction, "sandbox": ctx.sandbox is not None},
            )  # fmt: skip

        task = asyncio.create_task(
            jobs.run(
                ctx, job_id, user["id"], answer=body.answer, request=body.request, model=model,
                self_correction=self_correction, truncated=body.truncated,
            )
        )  # fmt: skip
        ctx.code_jobs.tasks.add(task)
    except BaseException:
        # También liberar si se cancela la petición mientras el routing está esperando.
        ctx.code_jobs.users.discard(user["id"])
        raise

    def done(finished: "asyncio.Task[None]") -> None:
        ctx.code_jobs.tasks.discard(finished)
        ctx.code_jobs.users.discard(user["id"])

    task.add_done_callback(done)
    return JSONResponse(
        {"id": job_id, "status": "queued", "self_correction": self_correction,
         "sandbox": ctx.sandbox is not None},
        status_code=202,
    )  # fmt: skip


@router.get("/validation/{job_id}")
def get_validation(job_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        row = jobs.get(db, user["id"], job_id)
    if row is None:
        raise NOT_FOUND
    return jobs.public(row)


@router.delete("/validation/{job_id}", status_code=204)
def delete_validation(
    job_id: str, request: Request, user: CurrentUser, ctx: Ctx
) -> Response:
    validate_origin(request, ctx)
    with ctx.database.connect() as db:
        row = jobs.get(db, user["id"], job_id)
        if row is None:
            raise NOT_FOUND
        if row["status"] not in jobs.DONE:
            raise HTTPException(
                status_code=409, detail="No se puede borrar una validación en curso"
            )
        if not jobs.delete(db, user["id"], job_id):
            raise HTTPException(
                status_code=409, detail="La validación cambió; vuelve a intentarlo"
            )
        record_event(
            db, "code.validation.delete", "success", actor_user_id=user["id"],
            target_type="code_validation", target_id=job_id, ip=client_ip(request),
        )
    return Response(status_code=204)


@router.get("/validation/{job_id}/logs")
def get_logs(job_id: str, user: CurrentUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        row = jobs.get(db, user["id"], job_id)
    if row is None:
        raise NOT_FOUND
    return {"id": row["id"], "status": row["status"], "logs": row["logs"] or ""}
