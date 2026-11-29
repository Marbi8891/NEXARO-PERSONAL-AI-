"""Data Lab (ADR-0028): pregunta al modelo sobre el RESUMEN de un conjunto de datos.

Los datos se procesan en el navegador y no se suben ni se guardan. Solo llega este resumen
(esquema, estadísticas y unas filas de muestra), que la interfaz enseña antes de enviarlo.
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from nexaro_api.assist import complete_once
from nexaro_api.deps import Ctx, CurrentUser, validate_origin
from nexaro_api.schemas import DataAnalyzeRequest
from products.datalab import analysis

router = APIRouter(prefix="/api/datalab", tags=["datalab"])


@router.post("/analyze")
async def analyze(
    body: DataAnalyzeRequest, request: Request, user: CurrentUser, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        message = analysis.build_user_message(body.summary.model_dump(), body.question)
    except analysis.AnalysisValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    result = await complete_once(
        ctx,
        user,
        rules=analysis.DATA_RULES,
        message=message,
        screened=body.question,
        model=body.model,
        agent="data",
    )
    return {"answer": result["text"], "refused": result["refused"]}
