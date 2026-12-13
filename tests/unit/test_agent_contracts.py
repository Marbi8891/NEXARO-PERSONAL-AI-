"""Contratos de la plataforma de agentes (Enterprise M1, ADR-EAP-002)."""

import uuid
from datetime import datetime, timezone
from typing import Any

import pytest
from pydantic import ValidationError

from products.agent_runtime.contracts import (
    MAX_PAYLOAD_BYTES,
    TERMINAL_STATUSES,
    TRANSITIONS,
    AgentMessage,
    AutonomyLevel,
    ContractError,
    ExecutionLimits,
    RiskLevel,
    TaskStatus,
    ToolCategory,
    ToolContract,
    approval_required,
    may_execute,
    may_retry,
    transition,
)

OBJ: dict[str, Any] = {"type": "object", "properties": {}}


def tool(**overrides: Any) -> ToolContract:
    data: dict[str, Any] = {
        "name": "documents.search",
        "version": 1,
        "category": ToolCategory.READ,
        "risk": RiskLevel.LOW,
        "side_effects": False,
        "idempotent": True,
        "required_permission": "documents:read",
        "timeout_seconds": 10,
        "input_schema": OBJ,
        "output_schema": OBJ,
    }
    data.update(overrides)
    return ToolContract(**data)


def writer(risk: RiskLevel = RiskLevel.LOW, **overrides: Any) -> ToolContract:
    data: dict[str, Any] = {
        "name": "workspace.write",
        "category": ToolCategory.WRITE,
        "risk": risk,
        "side_effects": True,
        "idempotent": False,
        "required_permission": "workspace:write",
    }
    return tool(**{**data, **overrides})


def message(**overrides: Any) -> AgentMessage:
    data: dict[str, Any] = {
        "message_id": uuid.uuid4(),
        "organization_id": "org-1",
        "run_id": uuid.uuid4(),
        "sender": "coordinator",
        "recipient": "developer",
        "kind": "task",
        "payload": {"goal": "x"},
        "created_at": datetime.now(timezone.utc),
    }
    data.update(overrides)
    return AgentMessage(**data)


# --- estados ---------------------------------------------------------------------------------


def test_every_status_has_transition_rules() -> None:
    assert set(TRANSITIONS) == set(TaskStatus)


def test_terminal_statuses_never_leave() -> None:
    for status in TERMINAL_STATUSES:
        assert TRANSITIONS[status] == frozenset()
        for target in TaskStatus:
            with pytest.raises(ContractError):
                transition(status, target)


def test_every_status_is_reachable_from_pending() -> None:
    seen, frontier = {TaskStatus.PENDING}, [TaskStatus.PENDING]
    while frontier:
        for nxt in TRANSITIONS[frontier.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    assert seen == set(TaskStatus)


def test_every_non_terminal_status_can_be_cancelled() -> None:
    for status in set(TaskStatus) - TERMINAL_STATUSES:
        assert transition(status, TaskStatus.CANCELLED) is TaskStatus.CANCELLED


def test_pending_cannot_complete_without_running() -> None:
    with pytest.raises(ContractError):
        transition(TaskStatus.PENDING, TaskStatus.COMPLETED)


def test_blocked_needs_a_person_before_running_again() -> None:
    with pytest.raises(ContractError):
        transition(TaskStatus.BLOCKED, TaskStatus.RUNNING)
    assert transition(TaskStatus.BLOCKED, TaskStatus.PENDING) is TaskStatus.PENDING


# --- límites ---------------------------------------------------------------------------------


def test_delegation_consumes_depth_and_never_grows_budget() -> None:
    parent = ExecutionLimits(max_delegation_depth=2, max_steps=10, max_cost_usd=1.0)
    assert parent.allows_delegation_of(
        ExecutionLimits(max_delegation_depth=1, max_steps=5, max_cost_usd=0.5)
    )
    assert not parent.allows_delegation_of(ExecutionLimits(max_delegation_depth=2, max_steps=5))
    assert not parent.allows_delegation_of(ExecutionLimits(max_delegation_depth=1, max_steps=11))
    assert not parent.allows_delegation_of(
        ExecutionLimits(max_delegation_depth=1, max_steps=5, max_cost_usd=2.0)
    )


def test_no_delegation_without_depth() -> None:
    assert not ExecutionLimits().allows_delegation_of(ExecutionLimits(max_steps=1))


def test_limits_reject_out_of_range_and_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ExecutionLimits(max_steps=0)
    with pytest.raises(ValidationError):
        ExecutionLimits(max_cost_usd=-1)
    with pytest.raises(ValidationError):
        ExecutionLimits(unlimited=True)  # type: ignore[call-arg]


# --- herramientas ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "category",
    [
        ToolCategory.WRITE,
        ToolCategory.EXECUTE,
        ToolCategory.COMMUNICATION,
        ToolCategory.ADMINISTRATION,
        ToolCategory.EXTERNAL,
    ],
)
def test_mutating_tool_cannot_claim_no_side_effects(category: ToolCategory) -> None:
    with pytest.raises(ValidationError):
        tool(category=category, risk=RiskLevel.CRITICAL, side_effects=False)


def test_administration_is_at_least_high_risk() -> None:
    with pytest.raises(ValidationError):
        tool(category=ToolCategory.ADMINISTRATION, side_effects=True, risk=RiskLevel.MEDIUM)


def test_external_is_at_least_medium_risk() -> None:
    with pytest.raises(ValidationError):
        tool(category=ToolCategory.EXTERNAL, side_effects=True, risk=RiskLevel.LOW)


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "Bad Name"},
        {"name": "../x"},
        {"required_permission": "admin"},
        {"timeout_seconds": 0},
        {"timeout_seconds": 601},
        {"input_schema": {"type": "string"}},
        {"output_schema": {}},
        {"version": 0},
    ],
)
def test_invalid_tool_contracts(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        tool(**overrides)


def test_tool_contract_is_immutable() -> None:
    contract = tool()
    with pytest.raises(ValidationError):
        contract.risk = RiskLevel.CRITICAL  # type: ignore[misc]


# --- mensajes --------------------------------------------------------------------------------


def test_message_round_trips_through_json() -> None:
    original = message()
    assert AgentMessage.model_validate_json(original.model_dump_json()) == original
    assert original.contract == "nexaro.agent_message.v1"


def test_message_rejects_unknown_fields_and_versions() -> None:
    with pytest.raises(ValidationError):
        message(approved=True)
    with pytest.raises(ValidationError):
        message(contract="nexaro.agent_message.v2")


def test_message_cannot_target_its_sender() -> None:
    with pytest.raises(ValidationError):
        message(recipient="coordinator")


def test_message_needs_timezone() -> None:
    with pytest.raises(ValidationError):
        message(created_at=datetime(2026, 12, 13, 12, 0))


def test_message_payload_is_bounded_and_serializable() -> None:
    with pytest.raises(ValidationError):
        message(payload={"x": "a" * MAX_PAYLOAD_BYTES})
    with pytest.raises(ValidationError):
        message(payload={"x": float("nan")})
    with pytest.raises(ValidationError):
        message(payload={"x": object()})


def test_message_is_immutable() -> None:
    msg = message()
    with pytest.raises(ValidationError):
        msg.recipient = "security"  # type: ignore[misc]


# --- autonomía -------------------------------------------------------------------------------


def test_l1_never_executes() -> None:
    assert not may_execute(AutonomyLevel.L1_ADVISORY, tool())
    with pytest.raises(ContractError):
        approval_required(AutonomyLevel.L1_ADVISORY, tool())


@pytest.mark.parametrize("level", list(AutonomyLevel)[1:])
def test_administration_and_critical_always_need_a_person(level: AutonomyLevel) -> None:
    admin = tool(
        name="org.members",
        category=ToolCategory.ADMINISTRATION,
        risk=RiskLevel.HIGH,
        side_effects=True,
        idempotent=False,
        required_permission="members:manage",
    )
    assert approval_required(level, admin)
    assert approval_required(level, writer(RiskLevel.CRITICAL))


def test_reads_run_without_approval_from_l2() -> None:
    for level in list(AutonomyLevel)[1:]:
        assert not approval_required(level, tool())


def test_side_effect_matrix() -> None:
    expected = {
        (AutonomyLevel.L2_ASSISTED, RiskLevel.LOW): True,
        (AutonomyLevel.L3_CONTROLLED_AUTO, RiskLevel.LOW): False,
        (AutonomyLevel.L3_CONTROLLED_AUTO, RiskLevel.MEDIUM): True,
        (AutonomyLevel.L4_ADVANCED, RiskLevel.MEDIUM): False,
        (AutonomyLevel.L4_ADVANCED, RiskLevel.HIGH): True,
    }
    for (level, risk), required in expected.items():
        assert approval_required(level, writer(risk)) is required


def test_higher_level_never_requires_more_approvals() -> None:
    levels = list(AutonomyLevel)[1:]
    for risk in RiskLevel:
        decisions = [approval_required(level, writer(risk)) for level in levels]
        # De L2 a L4 solo se puede pasar de «requiere» a «no requiere», nunca al revés.
        assert decisions == sorted(decisions, reverse=True)


# --- reintentos ------------------------------------------------------------------------------


def test_uncertain_side_effect_is_never_retried() -> None:
    assert not may_retry(writer(), attempt=1, max_attempts=3, definitely_not_applied=False)
    assert may_retry(writer(), attempt=1, max_attempts=3, definitely_not_applied=True)


def test_reads_and_idempotent_tools_retry_until_limit() -> None:
    idem = writer(idempotent=True)
    for contract in (tool(), idem):
        assert may_retry(contract, attempt=2, max_attempts=3, definitely_not_applied=False)
        assert not may_retry(contract, attempt=3, max_attempts=3, definitely_not_applied=True)


def test_retry_rejects_invalid_counters() -> None:
    with pytest.raises(ContractError):
        may_retry(tool(), attempt=0, max_attempts=3, definitely_not_applied=True)
