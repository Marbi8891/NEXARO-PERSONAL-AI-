"""Composición del orquestador (M3): modelo, agentes de `personal_ai` y motor de `agent_runtime`.

Los productos no se importan entre sí: aquí se juntan el prompt de cada agente (integrado o de
organización), el proveedor de IA y la lógica pura de `products.agent_runtime.orchestrator`.

Errores → resultado del paso (`StepFailedError`, sin contenido):
- `invalid_plan`: el plan no valida. El paso de plan tiene un único intento.
- `subtask_failed`: una hija falló o se canceló. El padre falla.
- `model_error`: el proveedor falló. Se reintenta según el paso (idempotente, 2 intentos).
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ai_gateway.errors import PolicyError, ProviderError
from ai_gateway.providers.base import ChatProvider
from ai_gateway.schemas import ChatMessage, CompletionRequest
from nexaro_core.database import Database, begin_write
from products.agent_runtime import engine, orchestrator
from products.agent_runtime.engine import ClaimedStep, StepOutcome, StepSpec
from products.agent_runtime.runner import Handler, StepFailedError
from products.personal_ai import org_agents
from products.personal_ai.agents import AGENTS
from products.personal_ai.custom_agents import AgentNotFoundError
from products.personal_ai.prompts import build_system_prompt

EXPERIENCE = "agent_run"  # atribución de uso (ADR-0029)
MAX_LISTED_AGENTS = 20


def first_steps() -> list[StepSpec]:
    """Pasos con los que nace una ejecución orquestada. El plan se intenta una vez: un plan no
    válido no se repite (coste de CPU del modelo local); la persona relanza si quiere."""
    return [StepSpec(orchestrator.PLAN, side_effects=False, idempotent=True, max_attempts=1)]


def _org_agent(db: sqlite3.Connection, organization_id: str, agent_id: str) -> dict[str, Any]:
    agent = org_agents.get_agent(db, organization_id, agent_id)
    if agent["status"] != "active" or agent["base_agent"] not in AGENTS:
        raise AgentNotFoundError
    return agent


def resolve(db: sqlite3.Connection, organization_id: str, name: str) -> dict[str, Any]:
    """Agente del plan → argumentos de `create_run`. Integrados por id; de organización, por id
    y solo si está activo (se fija su versión vigente)."""
    if name in AGENTS:
        return {"builtin_agent": name}
    try:
        agent = _org_agent(db, organization_id, name)
    except AgentNotFoundError:
        raise orchestrator.PlanError("Agente no disponible") from None
    return {"agent_id": agent["id"], "agent_version": agent["version"]}


def _agent_ok(db: sqlite3.Connection, organization_id: str) -> Callable[[str], bool]:
    def ok(name: str) -> bool:
        try:
            resolve(db, organization_id, name)
        except orchestrator.PlanError:
            return False
        return True

    return ok


def _catalog(db: sqlite3.Connection, organization_id: str) -> str:
    lines = [f"- {a.id}: {a.description}" for a in AGENTS.values()]
    rows = db.execute(
        "SELECT id, name, description FROM agents WHERE organization_id = ? AND status = 'active'"
        " ORDER BY name LIMIT ?",
        (organization_id, MAX_LISTED_AGENTS),
    ).fetchall()
    lines += [f"- {r['id']}: {r['name']} — {r['description'] or ''}".rstrip(" —") for r in rows]
    return "Agentes disponibles:\n" + "\n".join(lines)


@dataclass
class Orchestration:
    database: Database
    provider: ChatProvider
    model: str
    max_output_tokens: int

    def _profile(self, db: sqlite3.Connection, step: ClaimedStep) -> tuple[str, str]:
        """(agente base, instrucciones) del agente de la ejecución del paso."""
        if step.agent in AGENTS:
            return step.agent, ""
        try:
            agent = _org_agent(db, step.organization_id, step.agent)
        except AgentNotFoundError:
            raise StepFailedError("agent_unavailable", not_applied=True) from None
        return agent["base_agent"], agent["instructions"]

    async def _complete(self, step: ClaimedStep, base: str, system: str, user: str) -> str:
        request = CompletionRequest(
            model=self.model,
            messages=[
                ChatMessage(role="system", content=system),
                ChatMessage(role="user", content=user),
            ],
            max_output_tokens=self.max_output_tokens,
            organization_id=step.organization_id,
            experience=EXPERIENCE,
            agent=base,
        )
        try:
            result = await self.provider.complete(request)
        except (ProviderError, PolicyError):
            raise StepFailedError("model_error") from None
        return result.content

    async def plan(self, step: ClaimedStep) -> StepOutcome:
        def load() -> tuple[str, str, str, str]:
            with self.database.connect() as db:
                base, instructions = self._profile(db, step)
                goal = engine.goal(db, step.run_id)
                return base, instructions, goal, _catalog(db, step.organization_id)

        base, instructions, goal, catalog = await asyncio.to_thread(load)
        system = build_system_prompt(base, instructions) + orchestrator.PLAN_RULES
        text = await self._complete(step, base, system, f"{catalog}\n\nObjetivo: {goal}")

        def check() -> list[orchestrator.Subtask]:
            with self.database.connect() as db:
                return orchestrator.parse_plan(text, _agent_ok(db, step.organization_id))

        try:
            subtasks = await asyncio.to_thread(check)
        except orchestrator.PlanError:
            raise StepFailedError("invalid_plan", not_applied=True) from None
        return StepOutcome(
            output={"subtasks": [s.as_dict() for s in subtasks]},
            next_steps=orchestrator.plan_steps(subtasks),
        )

    def _dispatch(self, step: ClaimedStep) -> StepOutcome:
        with self.database.connect() as db:
            begin_write(db)
            try:
                return orchestrator.dispatch(db, step, resolve)
            except orchestrator.SubtaskFailedError:
                raise StepFailedError("subtask_failed", not_applied=True) from None
            except (orchestrator.PlanError, engine.RunError):
                raise StepFailedError("invalid_plan", not_applied=True) from None

    def _aggregate(self, step: ClaimedStep) -> StepOutcome:
        with self.database.connect() as db:
            return orchestrator.aggregate(db, step)

    async def task(self, step: ClaimedStep) -> StepOutcome:
        def load() -> tuple[str, str]:
            with self.database.connect() as db:
                return self._profile(db, step)

        base, instructions = await asyncio.to_thread(load)
        content = await self._complete(
            step, base, build_system_prompt(base, instructions), orchestrator.task_prompt(step)
        )
        return StepOutcome(
            output={"subtask": (step.input or {}).get("subtask"), "content": content}
        )

    def handlers(self) -> dict[str, Handler]:
        async def dispatch(step: ClaimedStep) -> StepOutcome:
            return await asyncio.to_thread(self._dispatch, step)

        async def aggregate(step: ClaimedStep) -> StepOutcome:
            return await asyncio.to_thread(self._aggregate, step)

        return {
            orchestrator.PLAN: self.plan,
            orchestrator.DISPATCH: dispatch,
            orchestrator.AGGREGATE: aggregate,
            orchestrator.TASK: self.task,
        }
