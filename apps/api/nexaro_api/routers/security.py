"""Endpoints de inspección de NEXARO SENTINEL."""

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from nexaro_api.deps import Ctx, CurrentUser, validate_origin
from nexaro_core.security.prompt_injection import inspect_prompt

router = APIRouter(prefix="/api/security", tags=["security"])


class PromptInspectionRequest(BaseModel):
    content: str = Field(min_length=1, max_length=32_000)
    source: Literal["user", "attachment", "document", "tool_result"] = "user"


@router.post("/inspect")
def inspect(
    request: Request, body: PromptInspectionRequest, user: CurrentUser, ctx: Ctx
) -> dict[str, object]:
    """Inspección manual autenticada. Nunca devuelve el contenido recibido."""
    validate_origin(request, ctx)
    result = inspect_prompt(body.content, source=body.source)
    return {
        "decision": result.decision,
        "risk_score": result.risk_score,
        "source": result.source,
        "findings": [
            {"category": item.category, "confidence": item.confidence} for item in result.findings
        ],
        "content_logged": False,
    }
