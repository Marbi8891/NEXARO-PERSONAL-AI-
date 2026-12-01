"""Validaciones de código en segundo plano (ADR-0041, Fase 5).

Una validación con autocorrección puede durar minutos en CPU (varias generaciones y ejecuciones),
así que no se hace dentro de la petición HTTP: POST crea la fila y lanza una tarea; GET consulta
el estado. Cada llamada al modelo ocupa un hueco de generación como el chat, y el trabajo entero
tiene un tiempo máximo. Al arrancar, lo que quedó a medias por un reinicio se marca como error.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ai_gateway.errors import PolicyError, ProviderError, describe_error
from ai_gateway.router import ROUTER_MODEL, select_model
from ai_gateway.schemas import ChatMessage, CompletionRequest
from code_validation import ValidationStatus, to_dict
from code_validation.loop import CorrectionResult, Generate, Generation, correct
from code_validation.sandbox import SandboxClient
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.security import TooBusy
from products.personal_ai.prompts import build_system_prompt

if TYPE_CHECKING:  # context.py importa este módulo: solo para tipos
    from nexaro_api.context import AppContext

logger = logging.getLogger("nexaro.code_validation")

MAX_LOG_CHARS = 20_000
EXPERIENCE = "code_validation"
DONE = frozenset({"VERIFIED", "PARTIALLY_VERIFIED", "NOT_EXECUTED", "FAILED", "error"})


class ModelBusy(Exception):
    """No hay hueco de generación: el chat u otra validación están usando el modelo."""


@dataclass
class CodeValidationJobs:
    """Tareas vivas (para no perderlas y cancelarlas al parar) y usuarios con una en curso."""

    tasks: set[asyncio.Task[None]] = field(default_factory=set)
    users: set[str] = field(default_factory=set)

    async def shutdown(self) -> None:
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)


def sandbox_client(settings: Settings) -> SandboxClient | None:
    if not settings.code_runner_url:
        return None
    return SandboxClient(
        settings.code_runner_url,
        settings.code_runner_token.get_secret_value(),
        timeout_seconds=settings.code_execution_timeout,
    )


def prompt_budget(settings: Settings) -> int:
    """Caracteres para el prompt de corrección: el contexto de Ollama menos la salida reservada,
    a ~3 caracteres por token (aproximación conservadora para código; ASSUMPTION)."""
    if settings.ollama_num_ctx is None:
        return 12_000
    return max(4_000, (settings.ollama_num_ctx - settings.output_tokens_code) * 3)


def correction_budget(settings: Settings) -> int:
    """Lo que puede ocupar el prompt del bucle: el presupuesto menos el prompt de sistema de la
    plataforma, que `_generator` antepone a las reglas de corrección (sin descontarlo, un prompt
    «dentro del presupuesto» se pasaba de num_ctx y Ollama lo recortaba en silencio)."""
    return prompt_budget(settings) - len(build_system_prompt("developer")) - len("\n\n")


def job_timeout(settings: Settings) -> float:
    attempts = 1 + (settings.code_max_retries if settings.code_self_correction_enabled else 0)
    return attempts * (settings.ai_timeout_seconds + settings.code_execution_timeout + 60)


def recover_interrupted(database: Database) -> int:
    with database.connect() as db:
        cursor = db.execute(
            "UPDATE code_validations SET status = 'error', error = ?, "
            "finished_at = CURRENT_TIMESTAMP WHERE status IN ('queued', 'running')",
            ("Interrumpida por un reinicio de NEXARO",),
        )
        return cursor.rowcount


def create(
    db: sqlite3.Connection,
    user_id: str,
    conversation_id: str | None,
    request: str,
    self_correction: bool,
    model: str | None,
    routing: dict[str, Any] | None,
) -> str:
    job_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO code_validations (id, user_id, conversation_id, request, self_correction, "
        "generation_model, routing) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (job_id, user_id, conversation_id, request, int(self_correction), model,
         json.dumps(routing) if routing else None),
    )  # fmt: skip
    return job_id


def get(db: sqlite3.Connection, user_id: str, job_id: str) -> sqlite3.Row | None:
    """Solo del propietario: lo ajeno responde igual que lo inexistente."""
    row: sqlite3.Row | None = db.execute(
        "SELECT * FROM code_validations WHERE id = ? AND user_id = ?", (job_id, user_id)
    ).fetchone()
    return row


def delete(db: sqlite3.Connection, user_id: str, job_id: str) -> bool:
    """Borra una validación terminal del propietario; no elimina trabajos en curso."""
    cursor = db.execute(
        "DELETE FROM code_validations WHERE id = ? AND user_id = ? AND status IN "
        "('VERIFIED', 'PARTIALLY_VERIFIED', 'NOT_EXECUTED', 'FAILED', 'error')",
        (job_id, user_id),
    )
    return cursor.rowcount == 1


def public(row: sqlite3.Row) -> dict[str, Any]:
    def load(column: str) -> Any:
        return json.loads(row[column]) if row[column] else None

    return {
        "id": row["id"],
        "status": row["status"],
        "done": row["status"] in DONE,
        "conversation_id": row["conversation_id"],
        "self_correction": bool(row["self_correction"]),
        "models": {
            "generation": row["generation_model"],
            "correction": row["correction_model"],
            "routing": load("routing"),
        },
        "attempts": row["attempts"],
        "stop_reason": row["stop_reason"],
        "error": row["error"],
        "report": load("report"),
        "history": load("history") or [],
        "files": load("files") or [],
        "duration_ms": row["duration_ms"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


async def resolve_model(
    ctx: AppContext, requested: str | None, request: str
) -> tuple[str | None, dict[str, Any]]:
    """Continuidad (ADR-0041): con el modelo que generó, se corrige con ese. Sin él, NEXARO
    Router con la tarea fijada en «coding» (prefiere qwen2.5-coder y familia)."""
    if requested and requested not in (ROUTER_MODEL, "auto"):
        return requested, {"task": "coding", "model": requested, "fallback": False,
                           "reason": "Modelo que generó el código."}  # fmt: skip
    lister = getattr(ctx.provider, "available_models", None)
    info: dict[str, Any] = await lister() if lister is not None else {}
    installed = info.get("models", []) if info.get("available") else []
    routing = select_model(request, installed, ctx.personal_ai.router_overrides, task="coding")
    return routing.model, routing.to_dict(ctx.personal_ai.model)


def _generator(ctx: AppContext, user_id: str) -> Generate:
    system = build_system_prompt("developer")
    settings = ctx.settings
    metrics = ctx.code_metrics

    async def generate(messages: list[ChatMessage], keep: str | None) -> Generation:
        try:
            lease = ctx.chat_guard.acquire(f"user:{user_id}")
        except TooBusy as busy:
            raise ModelBusy from busy
        started = time.monotonic()
        try:
            prompt = [
                ChatMessage(role="system", content=f"{system}\n\n{messages[0].content}"),
                *messages[1:],
            ]
            result = await ctx.provider.complete(
                CompletionRequest(
                    model=ctx.personal_ai.model,
                    messages=prompt,
                    max_output_tokens=settings.output_tokens_code,
                    model_override=keep,
                    user_id=user_id,
                    experience=EXPERIENCE,
                    agent="developer",
                )
            )
        finally:
            lease.release()
            metrics.increment("code_generation_requests_total")
            metrics.observe("code_generation_duration_seconds", time.monotonic() - started)
        truncated = bool(result.metrics and result.metrics.done_reason == "length")
        return Generation(result.content, result.model, truncated)

    return generate


def _record_metrics(ctx: AppContext, result: CorrectionResult) -> None:
    metrics = ctx.code_metrics
    for attempt in result.attempts:
        report = attempt.report
        metrics.increment("code_validation_runs_total")
        metrics.observe("code_validation_duration_seconds", attempt.validation_seconds)
        if report.status == ValidationStatus.FAILED:
            metrics.increment("code_validation_failures_total")
        if report.execution is not None:
            metrics.increment("code_sandbox_execution_total")
            metrics.observe("code_execution_duration_seconds", report.execution.duration_seconds)
        if any(i.type == "sandbox_unavailable" for i in report.issues):
            metrics.increment("code_sandbox_failures_total")
    metrics.increment("code_self_correction_attempts_total", len(result.attempts) - 1)
    if result.corrected:
        metrics.increment("code_self_correction_success_total")
    metrics.status(result.report.status.value)


def _finish(ctx: AppContext, job_id: str, started: float, **values: Any) -> None:
    values["duration_ms"] = round((time.monotonic() - started) * 1000)
    columns = ", ".join(f"{name} = ?" for name in values)
    with ctx.database.connect() as db:
        db.execute(
            f"UPDATE code_validations SET {columns}, finished_at = CURRENT_TIMESTAMP "  # noqa: S608 - nombres de columna fijos en este módulo
            "WHERE id = ?",
            (*values.values(), job_id),
        )


async def run(
    ctx: AppContext,
    job_id: str,
    user_id: str,
    *,
    answer: str,
    request: str,
    model: str | None,
    self_correction: bool,
    truncated: bool,
) -> None:
    started = time.monotonic()
    settings = ctx.settings
    with ctx.database.connect() as db:
        db.execute("UPDATE code_validations SET status = 'running' WHERE id = ?", (job_id,))
    try:
        result = await asyncio.wait_for(
            correct(
                request,
                answer,
                model,
                _generator(ctx, user_id),
                client=ctx.sandbox,
                truncated=truncated,
                max_retries=settings.code_max_retries if self_correction else 0,
                max_prompt_chars=correction_budget(settings),
            ),
            timeout=job_timeout(settings),
        )
    except asyncio.TimeoutError:
        _finish(ctx, job_id, started, status="error", error="Se superó el tiempo máximo")
        ctx.code_metrics.status("error")
        return
    except ModelBusy:
        _finish(ctx, job_id, started, status="error",
                error="El modelo está ocupado. Inténtalo de nuevo en unos segundos.")  # fmt: skip
        ctx.code_metrics.status("error")
        return
    except (PolicyError, ProviderError) as exc:
        _finish(ctx, job_id, started, status="error", error=describe_error(exc).message)
        ctx.code_metrics.status("error")
        return
    except asyncio.CancelledError:
        _finish(ctx, job_id, started, status="error", error="Cancelada al parar NEXARO")
        raise
    except Exception:  # el trabajo nunca se queda en «running»
        logger.exception("code_validation_failed", extra={"fields": {"job_id": job_id}})
        _finish(ctx, job_id, started, status="error", error="Error interno")
        ctx.code_metrics.status("error")
        return

    report = result.report
    corrections = [a.model for a in result.attempts[1:] if a.model]
    execution = report.execution
    _finish(
        ctx,
        job_id,
        started,
        status=report.status.value,
        attempts=len(result.attempts),
        stop_reason=result.stop_reason,
        correction_model=corrections[-1] if corrections else None,
        report=json.dumps(to_dict(report), ensure_ascii=False),
        history=json.dumps([a.summary() for a in result.attempts], ensure_ascii=False),
        files=json.dumps(
            [{"path": f.path, "content": f.content} for f in result.best.files],
            ensure_ascii=False,
        ),
        logs=execution.logs[-MAX_LOG_CHARS:] if execution else None,
    )
    _record_metrics(ctx, result)
    logger.info(
        "code_validation status=%s attempts=%s stop=%s",
        report.status.value, len(result.attempts), result.stop_reason,
    )  # fmt: skip
