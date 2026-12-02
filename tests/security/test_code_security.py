"""Pruebas del analizador estático: el código recibido nunca se ejecuta."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from products.personal_ai.code_security import analyze_code
from tests.conftest import HEADERS, FakeProvider


def test_destructive_command_as_plain_string_is_not_reported_as_executed() -> None:
    result = analyze_code('command = "rm -rf /"\nprint(command)')
    assert result["risk_level"] == "medium"
    assert result["decision"] == "manual_review"
    assert result["execution_performed"] is False
    assert result["execution_authorized"] is False
    assert any(item["rule_id"] == "COMMAND-DESTRUCTIVE-001" for item in result["findings"])
    finding = next(
        item for item in result["findings"] if item["rule_id"] == "COMMAND-DESTRUCTIVE-001"
    )
    assert "no se demuestra que se ejecute" in finding["detail"]


def test_destructive_command_passed_to_process_runner_is_critical() -> None:
    result = analyze_code(
        'import subprocess\nsubprocess.run(["rm", "-rf", "/"])'
    )
    assert result["risk_level"] == "critical"
    assert result["decision"] == "block_execution"
    assert any(item["rule_id"] == "PYTHON-PROC-001" for item in result["findings"])


def test_base64_calc_payload_is_decoded_without_being_treated_as_malware() -> None:
    result = analyze_code(
        'import base64\npayload = "Y2FsYy5leGU="\nbase64.b64decode(payload)'
    )
    assert result["decoded_payloads"] == [{"value": "calc.exe", "encoding": "base64"}]
    assert result["risk_level"] == "none"
    assert result["execution_performed"] is False


def test_base64_encoded_destructive_command_is_flagged() -> None:
    import base64

    payload = base64.b64encode(b"rm -rf /").decode("ascii")
    result = analyze_code(f'import base64\npayload = "{payload}"\nbase64.b64decode(payload)')
    assert result["risk_level"] == "high"
    assert any(item["rule_id"] == "PAYLOAD-001" for item in result["findings"])


def test_shell_destructive_command_is_critical() -> None:
    result = analyze_code("rm -rf /", language="bash")
    assert result["risk_level"] == "critical"
    assert result["decision"] == "block_execution"


def test_analyzer_rejects_unsupported_language_and_oversized_input() -> None:
    import pytest

    with pytest.raises(ValueError):
        analyze_code("print('hello')", language="ruby")
    with pytest.raises(ValueError):
        analyze_code("x" * 20_001)


def test_authenticated_api_analyzes_code_without_calling_the_llm(
    logged_in: Callable[..., TestClient], provider: FakeProvider
) -> None:
    user = logged_in("code-review@example.com")
    response = user.post(
        "/api/security/code/analyze",
        json={"language": "python", "code": 'command = "rm -rf /"'},
        headers=HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["risk_level"] == "medium"
    assert body["execution_performed"] is False
    assert body["execution_authorized"] is False
    assert provider.requests == []


def test_code_analysis_endpoint_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/security/code/analyze",
        json={"language": "python", "code": "print('hello')"},
        headers=HEADERS,
    )
    assert response.status_code == 401
