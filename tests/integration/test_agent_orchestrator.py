"""Orquestador M3: validación del plan, flujo de dos agentes de extremo a extremo con un modelo
falso determinista (sin Ollama), dependencias, fallo de una subtarea y cancelación en cascada."""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.errors import ProviderUnavailableError
from ai_gateway.schemas import CompletionRequest, CompletionResult
from nexaro_api.agent_orchestration import Orchestration
from nexaro_core.database import Database
from products.agent_runtime import engine, orchestrator, tools
from products.agent_runtime.contracts import ExecutionLimits
from products.agent_runtime.runner import Runner
from tests.conftest import HEADERS
from tests.integration.test_org_agents import create, create_org

Factory = Callable[..., TestClient]
AGENTS = {"research", "writer"}


def plan_json(*subtasks: dict[str, Any]) -> str:
    return json.dumps({"subtasks": list(subtasks)})


TWO_AGENTS = plan_json(
    {"id": "a", "agent": "research", "task": "Reúne datos sobre X", "depends_on": []},
    {"id": "b", "agent": "writer", "task": "Redacta un resumen", "depends_on": ["a"]},
)


class ScriptedModel:
    """Modelo falso: al coordinador le devuelve `plan`; a cada trabajador, una respuesta que
    depende solo de su agente, su tarea y cuántos resultados recibe como contexto."""

    name = "scripted"

    def __init__(self, plan: str = TWO_AGENTS, failing: frozenset[str] = frozenset()) -> None:
        self.plan = plan
        self.failing = failing
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        system, user = request.messages[0].content, request.messages[-1].content
        if "MODO COORDINADOR" in system:
            content = self.plan
        elif request.agent in self.failing:
            raise ProviderUnavailableError("caído")
        else:
            task = user.split("\n", 1)[0]
            content = f"{request.agent}:{task}|ctx={user.count('<resultado ')}"
        return CompletionResult(content=content, model=request.model, provider=self.name)

    async def health(self) -> bool:
        return True


# --- plan ------------------------------------------------------------------------------------


def test_plan_schema_uses_only_supported_keywords() -> None:
    tools.check_schema(orchestrator.PLAN_SCHEMA)


def test_valid_plan_is_ordered_by_dependencies_and_fences_are_tolerated() -> None:
    text = plan_json(
        {"id": "b", "agent": "writer", "task": "Redacta", "depends_on": ["a"]},
        {"id": "a", "agent": "research", "task": "Busca"},
    )
    plan = orchestrator.parse_plan(f"```json\n{text}\n```", AGENTS.__contains__)
    assert [s.id for s in plan] == ["a", "b"]
    assert plan[1].depends_on == ("a",)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Claro, aquí tienes el plan: {}", "no es JSON"),
        ('{"subtasks": []}', "no tiene subtareas"),
        ('{"pasos": []}', "fuera de esquema"),
        (plan_json({"id": "a", "agent": "research", "task": "x", "extra": 1}), "fuera de esquema"),
        (
            plan_json(*[{"id": f"t{i}", "agent": "research", "task": "x"} for i in range(7)]),
            "esquema",
        ),
        (
            plan_json(
                {"id": "a", "agent": "research", "task": "x"},
                {"id": "a", "agent": "writer", "task": "y"},
            ),
            "repetidos",
        ),
        (plan_json({"id": "A b", "agent": "research", "task": "x"}), "Id de subtarea"),
        (plan_json({"id": "a", "agent": "research", "task": "   "}), "vacía"),
        (
            plan_json({"id": "a", "agent": "research", "task": "x", "depends_on": ["a"]}),
            "Dependencias",
        ),
        (
            plan_json({"id": "a", "agent": "research", "task": "x", "depends_on": ["z"]}),
            "desconocida",
        ),
        (plan_json({"id": "a", "agent": "hacker", "task": "x"}), "Agente no disponible"),
        (
            plan_json(
                {"id": "a", "agent": "research", "task": "x", "depends_on": ["b"]},
                {"id": "b", "agent": "writer", "task": "y", "depends_on": ["a"]},
            ),
            "ciclo",
        ),
    ],
)
def test_invalid_plans_are_rejected_not_repaired(text: str, message: str) -> None:
    with pytest.raises(orchestrator.PlanError, match=message):
        orchestrator.parse_plan(text, AGENTS.__contains__)


def test_child_limits_consume_one_level_of_delegation() -> None:
    parent = ExecutionLimits(max_delegation_depth=2, max_steps=40)
    child = orchestrator.child_limits(parent)
    assert child.max_delegation_depth == 1 and child.max_steps == 40
    assert parent.allows_delegation_of(child)


# --- extremo a extremo -----------------------------------------------------------------------


def coordinator(owner: TestClient, org: str) -> str:
    response = create(
        owner,
        org,
        name="Coordinador",
        role="coordinator",
        autonomy_level=3,
        execution_limits={"max_delegation_depth": 1, "max_steps": 20},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def start(client: TestClient, org: str, agent_id: str, goal: str = "Informe sobre X") -> Any:
    return client.post(
        f"/api/organizations/{org}/runs",
        json={"agent_id": agent_id, "goal": goal, "orchestrate": True},
        headers=HEADERS,
    )


def drive(database: Database, model: ScriptedModel, ticks: int = 30) -> None:
    runner = Runner(
        database, Orchestration(database, model, "fake-model", 256).handlers(), lease_seconds=60
    )
    for _ in range(ticks):
        if not asyncio.run(runner.tick()):
            return


def trace(database: Database, org: str, run_id: str) -> list[str]:
    """Traza sin contenido: tipo y estado de cada paso, y las hijas con su agente."""
    with database.connect() as db:
        lines = [f"{s['kind']}:{s['status']}" for s in engine.list_steps(db, org, run_id)]
        for child in engine.children(db, run_id):
            lines.append(f"  {child['agent']}:{child['status']}")
    return lines


def test_two_agent_flow_end_to_end(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    run = start(owner, org, coordinator(owner, org)).json()
    model = ScriptedModel()
    drive(database, model)

    with database.connect() as db:
        parent = engine.get_run(db, org, run["id"])
        kids = engine.children(db, run["id"])
        results = engine.result_payloads(db, run["id"])[-1]["results"]
    assert parent["status"] == "completed", trace(database, org, run["id"])
    assert [(k["agent"], k["status"]) for k in kids] == [
        ("research", "completed"),
        ("writer", "completed"),
    ]
    # El escritor recibe solo el resultado de su dependencia, delimitado como dato.
    assert [r["content"] for r in results] == [
        "research:Reúne datos sobre X|ctx=0",
        "writer:Redacta un resumen|ctx=1",
    ]
    writer_prompt = model.requests[-1].messages[-1].content
    assert '<resultado subtarea="a">\nresearch:Reúne datos sobre X|ctx=0\n</resultado>' in (
        writer_prompt
    )
    # Orden: plan → a → b (b no arranca hasta que a termina), atribuido y de la organización.
    assert [r.agent for r in model.requests] == ["research", "research", "writer"]
    assert {r.organization_id for r in model.requests} == {org}
    assert {r.experience for r in model.requests} == {"agent_run"}
    assert trace(database, org, run["id"]) == [
        "orchestrator.plan:completed",
        "orchestrator.dispatch:completed",
        "orchestrator.dispatch:completed",
        "orchestrator.dispatch:completed",
        "orchestrator.aggregate:completed",
        "  research:completed",
        "  writer:completed",
    ]
    # La API muestra la ejecución hija con su padre, sin cruzar organizaciones.
    child = owner.get(f"/api/organizations/{org}/runs/{kids[0]['id']}").json()
    assert child["parent_run_id"] == run["id"]


def test_parent_waits_while_children_are_active(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    run = start(owner, org, coordinator(owner, org)).json()
    runner = Runner(
        database,
        Orchestration(database, ScriptedModel(), "fake-model", 256).handlers(),
        lease_seconds=60,
    )
    asyncio.run(runner.tick())  # plan
    asyncio.run(runner.tick())  # dispatch: crea la hija «a»
    with database.connect() as db:
        assert engine.get_run(db, org, run["id"])["status"] == "waiting"
        step = engine.claim_next(db, "otro", lease_ms=60_000)
    assert step is not None and step.kind == orchestrator.TASK  # nunca el dispatch del padre


def test_invalid_plan_fails_the_run_once_and_creates_nothing(
    logged_in: Factory, database: Database
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    run = start(owner, org, coordinator(owner, org)).json()
    model = ScriptedModel(plan="Primero investigo y luego escribo.")
    drive(database, model)
    with database.connect() as db:
        parent = engine.get_run(db, org, run["id"])
        assert engine.children(db, run["id"]) == []
    assert (parent["status"], parent["error_kind"]) == ("failed", "invalid_plan")
    assert len(model.requests) == 1  # sin reintento


def test_plan_cannot_use_an_agent_of_another_organization(
    logged_in: Factory, database: Database
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org, beta = create_org(owner), create_org(owner, "beta")
    foreign = create(owner, beta, name="Ajeno").json()["id"]
    run = start(owner, org, coordinator(owner, org)).json()
    drive(database, ScriptedModel(plan=plan_json({"id": "a", "agent": foreign, "task": "x"})))
    with database.connect() as db:
        assert engine.get_run(db, org, run["id"])["error_kind"] == "invalid_plan"


def test_org_agent_can_be_a_worker(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    worker = create(owner, org, name="Analista", instructions="Sé breve").json()
    run = start(owner, org, coordinator(owner, org)).json()
    model = ScriptedModel(plan=plan_json({"id": "a", "agent": worker["id"], "task": "Analiza"}))
    drive(database, model)
    with database.connect() as db:
        assert engine.get_run(db, org, run["id"])["status"] == "completed"
        kid = engine.children(db, run["id"])[0]
        assert engine.get_run(db, org, kid["id"])["agent_version"] == worker["version"]
    assert "Sé breve" in model.requests[-1].messages[0].content  # sus instrucciones


def test_failed_subtask_fails_the_parent_and_stops_dependants(
    logged_in: Factory, database: Database
) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    run = start(owner, org, coordinator(owner, org)).json()
    drive(database, ScriptedModel(failing=frozenset({"research"})))
    with database.connect() as db:
        parent = engine.get_run(db, org, run["id"])
        kids = engine.children(db, run["id"])
    assert (parent["status"], parent["error_kind"]) == ("failed", "subtask_failed")
    assert [(k["agent"], k["status"], k["error_kind"]) for k in kids] == [
        ("research", "failed", "model_error")
    ]  # «b» dependía de «a»: no llega a crearse


def test_cancel_cascades_to_children(logged_in: Factory, database: Database) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    run = start(owner, org, coordinator(owner, org)).json()
    drive(database, ScriptedModel(), ticks=2)  # plan + dispatch
    response = owner.post(f"/api/organizations/{org}/runs/{run['id']}/cancel", headers=HEADERS)
    assert response.status_code == 200, response.text
    with database.connect() as db:
        assert [k["status"] for k in engine.children(db, run["id"])] == ["cancelled"]
    drive(database, ScriptedModel())
    with database.connect() as db:
        assert engine.get_run(db, org, run["id"])["status"] == "cancelled"


def test_only_a_delegating_coordinator_can_orchestrate(logged_in: Factory) -> None:
    owner = logged_in("owner@example.com", role="admin")
    org = create_org(owner)
    worker = create(owner, org).json()["id"]
    assert start(owner, org, worker).status_code == 422
    builtin = owner.post(
        f"/api/organizations/{org}/runs",
        json={"builtin_agent": "research", "goal": "x", "orchestrate": True},
        headers=HEADERS,
    )
    assert builtin.status_code == 422
    assert "coordinador" in builtin.text
