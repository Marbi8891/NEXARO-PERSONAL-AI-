"""Cross-language compatibility tests for the Rust and Python AI Gateway DTOs."""

import json
from pathlib import Path

from ai_gateway.schemas import CompletionRequest


FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "contracts"
    / "fixtures"
    / "completion-request.json"
)


def test_shared_completion_request_fixture_is_valid_python_contract() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    request = CompletionRequest.model_validate(payload)

    assert request.model == "qwen2.5:3b"
    assert [message.role for message in request.messages] == ["system", "user"]
    assert request.temperature == 0.7
    assert request.model_override == "qwen2.5:3b"
    assert request.experience == "chat"
    assert request.agent == "general"
    assert request.project_id == "project-fixture"
