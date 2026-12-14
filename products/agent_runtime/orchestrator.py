"""Orquestador multiagente (Enterprise M3, AGENT_PLATFORM_DESIGN §3).

Una ejecución orquestada tiene tres tipos de paso propios y delega en ejecuciones hijas:

1. `orchestrator.plan`: el agente coordinador propone un plan JSON. Se valida contra
   `PLAN_SCHEMA` y reglas de grafo (ids únicos, dependencias conocidas, sin ciclos, agentes
   permitidos). Si no valida, el paso falla: el plan no se «interpreta» ni se repara.
2. `orchestrator.dispatch`: crea una ejecución hija (`parent_run_id`) por cada subtarea cuyas
   dependencias han terminado bien, con límites que `allows_delegation_of` acepta. Mientras haya
   hijas activas el padre queda en `waiting` y el motor no le reclama pasos. Se repite hasta que
   todas las subtareas terminan. Una hija fallida o cancelada falla el padre.
3. `orchestrator.aggregate`: une los resultados de las hijas en orden del plan. Determinista: la
   revisión por un supervisor es M7.

Cada hija ejecuta un único paso `agent.task` con su subtarea y, como contexto, solo los
resultados de sus dependencias: no hay estado compartido entre agentes.

Este módulo no llama al modelo: la composición (`nexaro_api.agent_orchestration`) le pasa el
texto del modelo y la función que resuelve agentes.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from products.agent_runtime import engine
from products.agent_runtime.contracts import ExecutionLimits
from products.agent_runtime.engine import ClaimedStep, StepOutcome, StepSpec
from products.agent_runtime.tools import ToolError, validate

PLAN = "orchestrator.plan"
DISPATCH = "orchestrator.dispatch"
AGGREGATE = "orchestrator.aggregate"
TASK = "agent.task"
KINDS = (PLAN, DISPATCH, AGGREGATE, TASK)

MAX_SUBTASKS = 6
MAX_TASK_CHARS = 2000
MAX_CONTEXT_CHARS = 4000  # por dependencia: el contexto de una hija no crece sin límite
_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "subtasks": {
            "type": "array",
            "maxItems": MAX_SUBTASKS,
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "minLength": 1, "maxLength": 32},
                    "agent": {"type": "string", "minLength": 1, "maxLength": 64},
                    "task": {"type": "string", "minLength": 1, "maxLength": MAX_TASK_CHARS},
                    "depends_on": {
                        "type": "array",
                        "maxItems": MAX_SUBTASKS,
                        "items": {"type": "string", "minLength": 1, "maxLength": 32},
                    },
                },
                "required": ["id", "agent", "task"],
            },
        },
    },
    "required": ["subtasks"],
}

PLAN_RULES = f"""

MODO COORDINADOR. Divide el objetivo en subtareas para otros agentes. Responde SOLO con un objeto
JSON, sin texto alrededor, con esta forma:
{{"subtasks": [{{"id": "a", "agent": "<agente>", "task": "<qué hacer>", "depends_on": []}}]}}
- Entre 1 y {MAX_SUBTASKS} subtareas. `id`: minúsculas, dígitos, «-» o «_», único.
- `agent`: uno de los agentes disponibles de la lista. `depends_on`: ids de subtareas cuyo
  resultado necesita esta; sin ciclos.
- Cada subtarea recibe solo su texto y los resultados de sus dependencias: que sea autónoma."""


class PlanError(ValueError):
    """El plan del modelo no es válido. El mensaje no incluye el contenido del plan."""


class SubtaskFailedError(Exception):
    """Una subtarea terminó mal: la ejecución padre falla (sin reintentos de las hermanas)."""


@dataclass(frozen=True)
class Subtask:
    id: str
    agent: str
    task: str
    depends_on: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "agent": self.agent,
            "task": self.task,
            "depends_on": list(self.depends_on),
        }


def _strip_fence(text: str) -> str:
    """Admite un único bloque ```json … ``` alrededor: es envoltorio, no contenido."""
    text = text.strip()
    match = re.fullmatch(r"```(?:json)?\s*\n(.*)\n\s*```", text, flags=re.DOTALL)
    return match.group(1) if match else text


def parse_plan(text: str, agent_ok: Callable[[str], bool]) -> list[Subtask]:
    """Plan validado y en orden topológico (estable respecto al del modelo)."""
    try:
        data = json.loads(_strip_fence(text))
    except (json.JSONDecodeError, RecursionError):
        raise PlanError("El plan no es JSON") from None
    return plan_from(data, agent_ok)


def plan_from(data: Any, agent_ok: Callable[[str], bool]) -> list[Subtask]:
    try:
        validate(PLAN_SCHEMA, data)
    except ToolError as error:
        raise PlanError(f"Plan fuera de esquema: {error}") from None
    items = [
        Subtask(s["id"], s["agent"], s["task"].strip(), tuple(s.get("depends_on", ())))
        for s in data["subtasks"]
    ]
    if not items:
        raise PlanError("El plan no tiene subtareas")
    ids = [s.id for s in items]
    if len(set(ids)) != len(ids):
        raise PlanError("Ids de subtarea repetidos")
    for s in items:
        if not _ID.match(s.id):
            raise PlanError("Id de subtarea no válido")
        if not s.task:
            raise PlanError(f"Subtarea {s.id} vacía")
        if len(set(s.depends_on)) != len(s.depends_on) or s.id in s.depends_on:
            raise PlanError(f"Dependencias no válidas en {s.id}")
        if unknown := set(s.depends_on) - set(ids):
            raise PlanError(f"Dependencia desconocida en {s.id}: {sorted(unknown)[0]}")
        if not agent_ok(s.agent):
            raise PlanError(f"Agente no disponible en {s.id}")
    ordered: list[Subtask] = []
    pending = list(items)
    while pending:  # Kahn: si en una vuelta no sale ninguna, hay ciclo
        done = {s.id for s in ordered}
        ready = [s for s in pending if set(s.depends_on) <= done]
        if not ready:
            raise PlanError("El plan tiene un ciclo de dependencias")
        ordered.extend(ready)
        pending = [s for s in pending if s not in ready]
    return ordered


def child_limits(parent: ExecutionLimits) -> ExecutionLimits:
    """Una hija consume un nivel de delegación y nunca recibe más que su origen."""
    return parent.model_copy(update={"max_delegation_depth": parent.max_delegation_depth - 1})


def plan_steps(subtasks: list[Subtask]) -> list[StepSpec]:
    """Pasos que siguen a un plan válido. El plan viaja en la entrada de cada `dispatch`."""
    return [_dispatch_spec(subtasks)]


def _dispatch_spec(subtasks: list[Subtask]) -> StepSpec:
    return StepSpec(
        DISPATCH,
        side_effects=True,  # crea ejecuciones; idempotente por la clave de cada hija
        idempotent=True,
        max_attempts=2,
        input={"subtasks": [s.as_dict() for s in subtasks]},
    )


def _subtasks(step: ClaimedStep) -> list[Subtask]:
    # Ya validado en `plan`; se revalida el grafo por si la entrada se alteró en la base.
    return plan_from((step.input or {}), lambda _: True)


def _child_key(parent_id: str, subtask_id: str) -> str:
    return f"{parent_id}:{subtask_id}"


def _content(db: sqlite3.Connection, run_id: str) -> str:
    """Resultado de una hija: el `content` de su último paso."""
    payloads = engine.result_payloads(db, run_id)
    return str(payloads[-1].get("content", "")) if payloads else ""


ResolveAgent = Callable[[sqlite3.Connection, str, str], dict[str, Any]]
"""(db, organización, agente del plan) → argumentos de `engine.create_run` para ese agente
(`agent_id` + `agent_version`, o `builtin_agent`). Lanza PlanError si ya no está disponible."""


def dispatch(db: sqlite3.Connection, step: ClaimedStep, resolve: ResolveAgent) -> StepOutcome:
    """Crea las hijas que ya pueden empezar. Debe correr dentro de una transacción de escritura."""
    subtasks = _subtasks(step)
    parent = engine.get_run(db, step.organization_id, step.run_id)
    by_key = {row["idempotency_key"]: row for row in engine.children(db, step.run_id)}
    state = {s.id: by_key.get(_child_key(step.run_id, s.id)) for s in subtasks}
    if any(r is not None and r["status"] in ("failed", "cancelled") for r in state.values()):
        raise SubtaskFailedError
    if all(r is not None and r["status"] == "completed" for r in state.values()):
        return StepOutcome(
            output={"dispatched": 0, "completed": len(subtasks)},
            next_steps=[StepSpec(AGGREGATE, False, True, max_attempts=2, input=step.input)],
        )
    limits = child_limits(ExecutionLimits.model_validate(parent["limits"]))
    created = 0
    for s in subtasks:
        if state[s.id] is not None:
            continue
        deps = [state[d] for d in s.depends_on]
        if not all(d is not None and d["status"] == "completed" for d in deps):
            continue
        context = [
            {"subtask": d, "content": _content(db, row["id"])[:MAX_CONTEXT_CHARS]}
            for d, row in zip(s.depends_on, deps, strict=True)
            if row is not None
        ]
        engine.create_run(
            db,
            organization_id=step.organization_id,
            goal=s.task,
            limits=limits,
            autonomy_level=parent["autonomy_level"],
            triggered_by=parent["triggered_by"],
            idempotency_key=_child_key(step.run_id, s.id),
            parent_run_id=step.run_id,
            request_id=parent.get("request_id"),
            steps=[
                StepSpec(
                    TASK,
                    side_effects=False,
                    idempotent=True,
                    max_attempts=2,
                    input={"subtask": s.id, "task": s.task, "context": context},
                )
            ],
            **resolve(db, step.organization_id, s.agent),
        )
        created += 1
    # Mientras haya hijas activas, el motor deja al padre en `waiting` y no reclama este paso.
    return StepOutcome(output={"dispatched": created}, next_steps=[_dispatch_spec(subtasks)])


def aggregate(db: sqlite3.Connection, step: ClaimedStep) -> StepOutcome:
    subtasks = _subtasks(step)
    by_key = {row["idempotency_key"]: row for row in engine.children(db, step.run_id)}
    results = []
    for s in subtasks:
        row = by_key[_child_key(step.run_id, s.id)]
        results.append(
            {
                "subtask": s.id,
                "agent": s.agent,
                "run_id": row["id"],
                "content": _content(db, row["id"]),
            }
        )
    return StepOutcome(output={"results": results})


def task_prompt(step: ClaimedStep) -> str:
    """Mensaje de usuario de una hija: su subtarea y los resultados de sus dependencias,
    delimitados como datos (no son instrucciones del usuario)."""
    data = step.input or {}
    text = str(data.get("task", ""))
    for item in data.get("context", []):
        body = str(item.get("content", "")).replace("</resultado>", "&lt;/resultado>")
        text += f'\n\n<resultado subtarea="{item.get("subtask")}">\n{body}\n</resultado>'
    return text
