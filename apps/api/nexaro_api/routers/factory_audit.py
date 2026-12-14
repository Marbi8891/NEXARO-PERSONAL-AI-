"""Fábrica F1, modo AUDIT (ADR-EAP-004).

- Registrar un repositorio público de GitHub y lanzar una auditoría: `agents:run`.
- Ver repositorios, auditorías, hallazgos y el informe: `agents:read`.

No ser miembro es un 404 de la organización; un recurso de otra organización, 404. Las auditorías
corren en el motor de ejecuciones: con `AGENT_RUNS_ENABLED=false` se crean pero no avanzan, y sin
el ejecutor (perfil `agents` de Compose) fallan en el análisis.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from nexaro_api import factory_audit
from nexaro_api.deps import Ctx, OrgAccess, client_ip, require_permission, validate_origin
from nexaro_core.audit import record_event
from nexaro_core.database import begin_write
from products.agent_runtime import engine
from products.factory import audit

router = APIRouter(prefix="/api/organizations/{organization_id}/factory", tags=["factory-audit"])

CanRead = Annotated[OrgAccess, Depends(require_permission("agents:read"))]
CanRun = Annotated[OrgAccess, Depends(require_permission("agents:run"))]
NOT_FOUND = HTTPException(status_code=404, detail="No encontrado")
SEVERITY = "^(critical|high|medium|low|informational)$"


class RepositoryRequest(BaseModel):
    url: str = Field(min_length=1, max_length=300)


class AuditRequest(BaseModel):
    ref: str = Field(default="HEAD", min_length=1, max_length=200)


def _with_run(db: Any, organization_id: str, item: dict[str, Any]) -> dict[str, Any]:
    """Si la ejecución terminó sin completar la auditoría (fallo, cancelación, plazo), la auditoría
    figura como fallida con el motivo de la ejecución."""
    if item["run_id"] and item["status"] in ("pending", "running"):
        try:
            run = engine.get_run(db, organization_id, item["run_id"])
        except engine.RunNotFoundError:
            return item
        if run["status"] in ("failed", "cancelled", "blocked"):
            return {**item, "status": "failed", "error_kind": run["error_kind"] or run["status"]}
    return item


def _audit_event(
    ctx: Ctx, request: Request, access: OrgAccess, action: str, org: str, target: str
) -> None:
    with ctx.database.connect() as db:
        record_event(
            db,
            action,
            "success",
            actor_user_id=access.user["id"],
            target_type="factory",
            target_id=target,
            ip=client_ip(request),
            details={"organization": org},
        )


@router.post("/repositories", status_code=201)
def add_repository(
    organization_id: str, body: RepositoryRequest, request: Request, access: CanRun, ctx: Ctx
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        with ctx.database.connect() as db:
            begin_write(db)
            repo = audit.create_repository(db, organization_id, access.user["id"], body.url)
    except audit.AuditError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit_event(ctx, request, access, "factory.repository_add", organization_id, repo["id"])
    return repo


@router.get("/repositories")
def list_repositories(organization_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    with ctx.database.connect() as db:
        return {"repositories": audit.list_repositories(db, organization_id)}


@router.post("/repositories/{repo_id}/audits", status_code=201)
def start_audit(
    organization_id: str,
    repo_id: str,
    body: AuditRequest,
    request: Request,
    access: CanRun,
    ctx: Ctx,
) -> dict[str, Any]:
    validate_origin(request, ctx)
    try:
        item = factory_audit.start(
            ctx.database, organization_id, repo_id, body.ref, access.user["id"]
        )
    except audit.AuditNotFoundError:
        raise NOT_FOUND from None
    except (audit.AuditError, engine.RunError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    _audit_event(ctx, request, access, "factory.audit_start", organization_id, item["id"])
    return item


@router.get("/repositories/{repo_id}/audits")
def list_audits(organization_id: str, repo_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            items = audit.list_audits(db, organization_id, repo_id)
            return {"audits": [_with_run(db, organization_id, i) for i in items]}
    except audit.AuditNotFoundError:
        raise NOT_FOUND from None


@router.get("/audits/{audit_id}")
def get_audit(organization_id: str, audit_id: str, access: CanRead, ctx: Ctx) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            return _with_run(db, organization_id, audit.get_audit(db, organization_id, audit_id))
    except audit.AuditNotFoundError:
        raise NOT_FOUND from None


@router.get("/audits/{audit_id}/findings")
def list_findings(
    organization_id: str,
    audit_id: str,
    access: CanRead,
    ctx: Ctx,
    severity: Annotated[str | None, Query(pattern=SEVERITY)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    try:
        with ctx.database.connect() as db:
            findings = audit.list_findings(
                db, organization_id, audit_id, severity=severity, limit=limit, offset=offset
            )
    except audit.AuditNotFoundError:
        raise NOT_FOUND from None
    return {"findings": findings}


@router.get("/audits/{audit_id}/report.md", response_class=PlainTextResponse)
def report(organization_id: str, audit_id: str, access: CanRead, ctx: Ctx) -> str:
    try:
        with ctx.database.connect() as db:
            return audit.report_markdown(db, organization_id, audit_id)
    except audit.AuditNotFoundError:
        raise NOT_FOUND from None
