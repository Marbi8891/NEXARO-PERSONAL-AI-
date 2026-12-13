"""NEXARO Knowledge (ADR-0058): estado del índice semántico y reindexado. Solo administradores.

El estado son recuentos (fragmentos, indexados, pendientes); nunca contenido. Reindexar calcula
los vectores que faltan en segundo plano y responde al momento: con CPU, un índice grande tarda
minutos y no debe tener una petición HTTP abierta.
"""

from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from nexaro_api.deps import AdminUser, Ctx, client_ip, validate_origin
from nexaro_core.audit import record_event

router = APIRouter(prefix="/api/admin/knowledge", tags=["knowledge"])


@router.get("/status")
def status(admin: AdminUser, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        report: dict[str, Any] = ctx.personal_ai.knowledge.status(db)
    return report


@router.post("/reindex", status_code=202)
def reindex(
    request: Request, admin: AdminUser, ctx: Ctx, background: BackgroundTasks
) -> dict[str, Any]:
    validate_origin(request, ctx)
    knowledge = ctx.personal_ai.knowledge
    if not knowledge.enabled:
        raise HTTPException(
            status_code=409,
            detail="La búsqueda semántica está desactivada: configura EMBEDDING_MODEL",
        )
    background.add_task(knowledge.index, None)
    with ctx.database.connect() as db:
        record_event(
            db,
            "knowledge.reindex",
            "success",
            actor_user_id=admin["id"],
            ip=client_ip(request),
            details={"model": knowledge.model},
        )
    return {"status": "scheduled", "model": knowledge.model}
