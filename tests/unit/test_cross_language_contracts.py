"""Cross-language compatibility tests for the Rust and Python AI Gateway DTOs."""


def test_shared_completion_request_fixture_is_valid_python_contract() -> None:
    from ai_gateway.schemas import CompletionRequest

    with open("contracts/fixtures/completion-request.json", encoding="utf-8") as fixture:
        request = CompletionRequest.model_validate_json(fixture.read())

    assert request.model == "qwen2.5:3b"
    assert [message.role for message in request.messages] == ["system", "user"]
    assert request.temperature == 0.7
    assert request.model_override == "qwen2.5:3b"
    assert request.organization_id == "org-fixture"
    assert request.api_key_id == "key-fixture"
    assert request.experience == "chat"
    assert request.agent == "general"
    assert request.project_id == "project-fixture"


def test_python_contract_preserves_large_positive_max_output_tokens() -> None:
    from ai_gateway.schemas import CompletionRequest

    request = CompletionRequest(
        model="test",
        messages=[{"role": "user", "content": "test"}],
        max_output_tokens=2**128,
    )

    assert request.max_output_tokens == 2**128


def test_python_integer_contracts_are_unbounded_for_usage_metrics() -> None:
    from ai_gateway.schemas import InferenceMetrics

    metrics = InferenceMetrics(prompt_tokens=-(2**128), tokens=2**128)
    assert metrics.prompt_tokens == -(2**128)
    assert metrics.tokens == 2**128
