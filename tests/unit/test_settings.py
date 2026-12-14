from pathlib import Path

import pytest
from pydantic import ValidationError

from nexaro_core.config import Settings


def test_defaults_are_safe_for_local_development() -> None:
    settings = Settings()
    assert settings.environment == "development"
    assert settings.cookie_secure is False
    assert all(
        o.startswith("http://127.0.0.1") or o.startswith("http://localhost")
        for o in settings.allowed_origins
    )


def test_environment_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_PATH", "/data/x.db")
    monkeypatch.setenv("OLLAMA_MODEL", "otro:1b")
    monkeypatch.setenv("ALLOWED_ORIGINS", "http://a.test, http://b.test")
    settings = Settings()
    assert settings.database_path == Path("/data/x.db")
    assert settings.ollama_model == "otro:1b"
    assert settings.allowed_origins == frozenset({"http://a.test", "http://b.test"})


PROD_IAM = {
    "iam_totp_encryption_key": "A" * 43 + "=",
    "iam_webauthn_origin": frozenset({"https://a.test"}),
}


def test_production_requires_secure_cookie_and_https_origins() -> None:
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(
            environment="production",
            cookie_secure=False,
            allowed_origins=frozenset({"https://a.test"}),
            **PROD_IAM,
        )
    with pytest.raises(ValidationError, match="https"):
        Settings(
            environment="production",
            cookie_secure=True,
            allowed_origins=frozenset({"http://a.test"}),
            **PROD_IAM,
        )
    ok = Settings(
        environment="production",
        cookie_secure=True,
        allowed_origins=frozenset({"https://a.test"}),
        **PROD_IAM,
    )
    assert ok.environment == "production"


def test_production_requires_iam_key_and_https_webauthn_origin() -> None:
    base = {
        "environment": "production",
        "cookie_secure": True,
        "allowed_origins": frozenset({"https://a.test"}),
    }
    with pytest.raises(ValidationError, match="IAM_TOTP_ENCRYPTION_KEY"):
        Settings(**base, iam_webauthn_origin=frozenset({"https://a.test"}))
    with pytest.raises(ValidationError, match="IAM_WEBAUTHN_ORIGIN"):
        Settings(**base, iam_totp_encryption_key="A" * 43 + "=")


def test_mail_backend_requires_its_configuration() -> None:
    with pytest.raises(ValidationError, match="SMTP_HOST"):
        Settings(iam_mail_backend="smtp", iam_public_base_url="https://a.test")
    with pytest.raises(ValidationError, match="IAM_PUBLIC_BASE_URL"):
        Settings(iam_mail_backend="file")
    assert Settings(iam_mail_backend="file", iam_public_base_url="https://a.test")


def test_recovery_token_ttl_cannot_exceed_15_minutes() -> None:
    with pytest.raises(ValidationError):
        Settings(iam_recovery_token_ttl=901)


def test_invalid_numeric_limits_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(login_max_attempts=0)


def test_breaker_threshold_matches_the_native_u32_contract() -> None:
    assert Settings(ai_breaker_threshold=1).ai_breaker_threshold == 1
    assert (
        Settings(ai_breaker_threshold=4_294_967_295).ai_breaker_threshold
        == 4_294_967_295
    )
    for threshold in (0, -1, 4_294_967_296):
        with pytest.raises(ValidationError):
            Settings(ai_breaker_threshold=threshold)


CLOUD = {
    "ai_provider_order": ("ollama", "bedrock"),
    "ai_allow_cloud": True,
    "ai_cloud_monthly_budget_usd": 20.0,
    "aws_region": "eu-west-1",
    "bedrock_model_id": "m",
    "bedrock_price_input_per_1k": 0.003,
    "bedrock_price_output_per_1k": 0.015,
}


def test_gateway_defaults_to_local_only() -> None:
    settings = Settings()
    assert settings.ai_provider_order == ("ollama",) and settings.ai_allow_cloud is False


def test_provider_order_is_parsed_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER_ORDER", "ollama, bedrock")
    monkeypatch.setenv("AI_ALLOW_CLOUD", "true")
    monkeypatch.setenv("AI_CLOUD_MONTHLY_BUDGET_USD", "20")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "m")
    monkeypatch.setenv("BEDROCK_PRICE_INPUT_PER_1K", "0.003")
    monkeypatch.setenv("BEDROCK_PRICE_OUTPUT_PER_1K", "0.015")
    assert Settings().ai_provider_order == ("ollama", "bedrock")


def test_cloud_cannot_be_enabled_by_accident() -> None:
    assert Settings(**CLOUD).ai_provider_order == ("ollama", "bedrock")
    for missing, message in (
        ("ai_allow_cloud", "AI_ALLOW_CLOUD"),
        ("ai_cloud_monthly_budget_usd", "AI_CLOUD_MONTHLY_BUDGET_USD"),
        ("aws_region", "AWS_REGION"),
        ("bedrock_price_output_per_1k", "BEDROCK_MODEL_ID"),
    ):
        with pytest.raises(ValidationError, match=message):
            Settings(**{**CLOUD, missing: False if missing == "ai_allow_cloud" else None})


def test_unknown_or_empty_provider_order_is_rejected() -> None:
    with pytest.raises(ValidationError, match="desconocidos"):
        Settings(ai_provider_order=("openai",))
    with pytest.raises(ValidationError):
        Settings(ai_provider_order=())
    with pytest.raises(ValidationError, match="SAGEMAKER_ENDPOINT"):
        Settings(**{**CLOUD, "ai_provider_order": ("sagemaker",)})


def test_router_settings_accept_empty_values_from_compose(monkeypatch: pytest.MonkeyPatch) -> None:
    # compose.yaml pasa «» cuando la variable no está en el .env (ADR-0049).
    for name in (
        "NEXARO_ROUTER_CONFIDENCE_THRESHOLD",
        "NEXARO_ROUTER_MAX_PARAMS_B",
        "NEXARO_ROUTER_WEIGHTS",
        "NEXARO_ROUTER_MODEL_DATA",
    ):
        monkeypatch.setenv(name, "")
    settings = Settings()
    assert settings.router_confidence_threshold is None
    assert settings.router_max_params_b is None
    assert settings.router_model_data == ""
    monkeypatch.setenv("NEXARO_ROUTER_CONFIDENCE_THRESHOLD", "1.5")
    with pytest.raises(ValueError):
        Settings()


def test_invalid_router_weights_stop_the_app(settings: Settings) -> None:
    from nexaro_api.main import create_app

    with pytest.raises(ValueError, match="Peso desconocido"):
        create_app(settings.model_copy(update={"router_weights": "velocidad=1"}))


def test_agent_workspace_root_defaults_next_to_the_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AGENT_WORKSPACE_ROOT", "")  # compose pasa «» si no se configura
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "nexaro.db"))
    assert Settings().workspace_root == tmp_path / "agent-workspaces"
    monkeypatch.setenv("AGENT_WORKSPACE_ROOT", str(tmp_path / "ws"))
    assert Settings().workspace_root == tmp_path / "ws"


def test_sagemaker_requires_a_conservative_maximum_cost_per_request() -> None:
    config = {
        "ai_provider_order": ("sagemaker",),
        "ai_allow_cloud": True,
        "ai_cloud_monthly_budget_usd": 20.0,
        "aws_region": "eu-west-1",
        "sagemaker_endpoint": "endpoint-a",
    }
    with pytest.raises(ValidationError, match="SAGEMAKER_MAX_REQUEST_COST_USD"):
        Settings(**config)

    configured = Settings(**{**config, "sagemaker_max_request_cost_usd": 0.25})
    assert configured.sagemaker_max_request_cost_usd == pytest.approx(0.25)


def test_zero_bedrock_token_prices_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(**{**CLOUD, "bedrock_price_input_per_1k": 0.0})
    with pytest.raises(ValidationError):
        Settings(**{**CLOUD, "bedrock_price_output_per_1k": 0.0})
