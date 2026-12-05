//! Shared, versioned data-transfer objects for the NEXARO AI Gateway.
//!
//! These types mirror the public fields in Python's `ai_gateway.schemas`. Keep the JSON
//! compatibility fixture in `contracts/fixtures` valid in both language test suites.

use serde::{Deserialize, Serialize};
use std::fmt;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ChatRole {
    System,
    User,
    Assistant,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ChatMessage {
    pub role: ChatRole,
    pub content: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompletionRequest {
    pub model: String,
    pub messages: Vec<ChatMessage>,
    pub max_output_tokens: Option<serde_json::Number>,
    pub temperature: Option<f64>,
    pub timeout_seconds: Option<f64>,
    pub model_override: Option<String>,
    pub user_id: Option<String>,
    pub organization_id: Option<String>,
    pub api_key_id: Option<String>,
    pub experience: Option<String>,
    pub agent: Option<String>,
    pub project_id: Option<String>,
}

impl CompletionRequest {
    /// Validate the constraints declared by Python's Pydantic CompletionRequest.
    pub fn validate(&self) -> Result<(), ContractError> {
        if self.model.is_empty() {
            return Err(ContractError::MissingModel);
        }
        if self.messages.is_empty() {
            return Err(ContractError::EmptyMessages);
        }
        if let Some(value) = &self.max_output_tokens {
            let digits = value.to_string();
            if digits == "0" || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
                return Err(ContractError::InvalidMaxOutputTokens);
            }
        }
        if let Some(value) = self.temperature {
            if !value.is_finite() || !(0.0..=2.0).contains(&value) {
                return Err(ContractError::InvalidTemperature);
            }
        }
        if let Some(value) = self.timeout_seconds {
            if !value.is_finite() || value <= 0.0 {
                return Err(ContractError::InvalidTimeout);
            }
        }
        if let Some(value) = &self.model_override {
            if !(1..=200).contains(&value.chars().count()) {
                return Err(ContractError::InvalidModelOverride);
            }
        }
        check_max_chars(self.experience.as_deref(), "experience", 40)?;
        check_max_chars(self.agent.as_deref(), "agent", 64)?;
        check_max_chars(self.project_id.as_deref(), "project_id", 64)?;
        Ok(())
    }
}

fn check_max_chars(
    value: Option<&str>,
    field: &'static str,
    max: usize,
) -> Result<(), ContractError> {
    if value.is_some_and(|text| text.chars().count() > max) {
        return Err(ContractError::FieldTooLong { field, max });
    }
    Ok(())
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ContractError {
    MissingModel,
    EmptyMessages,
    InvalidMaxOutputTokens,
    InvalidTemperature,
    InvalidTimeout,
    InvalidModelOverride,
    FieldTooLong { field: &'static str, max: usize },
}

impl fmt::Display for ContractError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::MissingModel => write!(formatter, "model must not be empty"),
            Self::EmptyMessages => write!(formatter, "messages must contain at least one item"),
            Self::InvalidMaxOutputTokens => write!(formatter, "max_output_tokens must be positive"),
            Self::InvalidTemperature => write!(formatter, "temperature must be between 0 and 2"),
            Self::InvalidTimeout => write!(formatter, "timeout_seconds must be positive"),
            Self::InvalidModelOverride => {
                write!(formatter, "model_override must contain 1 to 200 characters")
            }
            Self::FieldTooLong { field, max } => {
                write!(formatter, "{field} must contain at most {max} characters")
            }
        }
    }
}

impl std::error::Error for ContractError {}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct InferenceMetrics {
    pub ttft_ms: Option<f64>,
    pub load_ms: Option<f64>,
    pub prompt_eval_ms: Option<f64>,
    pub generation_ms: Option<f64>,
    pub total_ms: Option<f64>,
    pub prompt_tokens: Option<serde_json::Number>,
    pub tokens: Option<serde_json::Number>,
    pub done_reason: Option<String>,
}

impl InferenceMetrics {
    pub fn tokens_per_second(&self) -> Option<f64> {
        let tokens = self.tokens.as_ref()?.as_f64()?;
        let generation_ms = self.generation_ms?;
        if tokens == 0.0
            || !tokens.is_finite()
            || generation_ms == 0.0
            || !generation_ms.is_finite()
        {
            return None;
        }
        Some((tokens / (generation_ms / 1_000.0) * 100.0).round() / 100.0)
    }
}

#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct StreamChunk {
    #[serde(default)]
    pub content: String,
    #[serde(default)]
    pub done: bool,
    pub metrics: Option<InferenceMetrics>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompletionResult {
    pub content: String,
    pub model: String,
    pub provider: String,
    pub input_tokens: Option<serde_json::Number>,
    pub output_tokens: Option<serde_json::Number>,
    #[serde(default)]
    pub latency_ms: f64,
    pub metrics: Option<InferenceMetrics>,
}

#[cfg(test)]
mod tests {
    use super::*;

    const FIXTURE: &str = include_str!("../../../contracts/fixtures/completion-request.json");

    #[test]
    fn completion_request_matches_shared_json_fixture() {
        let request: CompletionRequest =
            serde_json::from_str(FIXTURE).expect("fixture must deserialize");
        request.validate().expect("fixture must satisfy contract");
        let encoded = serde_json::to_value(&request).expect("request must serialize");
        let decoded: CompletionRequest =
            serde_json::from_value(encoded).expect("serialized request must deserialize");
        assert_eq!(decoded, request);
    }

    #[test]
    fn preserves_arbitrarily_large_positive_output_token_limits() {
        let json = concat!(
            r#"{"model":"test","messages":[{"role":"user","content":"test"}],"#,
            r#""max_output_tokens":340282366920938463463374607431768211456}"#
        );
        let request: CompletionRequest =
            serde_json::from_str(json).expect("large integer must deserialize");
        request
            .validate()
            .expect("large positive integer must be valid");
        assert_eq!(
            request
                .max_output_tokens
                .as_ref()
                .expect("value must be present")
                .to_string(),
            "340282366920938463463374607431768211456"
        );
        let encoded = serde_json::to_string(&request).expect("request must serialize");
        assert!(encoded.contains(r#""max_output_tokens":340282366920938463463374607431768211456"#));
    }

    #[test]
    fn rejects_non_positive_output_token_limits() {
        for value in ["0", "-1"] {
            let json = format!(
                concat!(
                    r#"{{"model":"test","messages":[{{"role":"user","content":"test"}}],"#,
                    r#""max_output_tokens":{}}}"#
                ),
                value
            );
            let request: CompletionRequest =
                serde_json::from_str(&json).expect("numeric value must deserialize");
            assert_eq!(
                request.validate(),
                Err(ContractError::InvalidMaxOutputTokens)
            );
        }
    }

    #[test]
    fn rejects_invalid_temperature_and_empty_messages() {
        let mut request: CompletionRequest =
            serde_json::from_str(FIXTURE).expect("fixture must deserialize");
        request.temperature = Some(2.1);
        assert_eq!(request.validate(), Err(ContractError::InvalidTemperature));

        request.temperature = Some(0.7);
        request.messages.clear();
        assert_eq!(request.validate(), Err(ContractError::EmptyMessages));
    }

    #[test]
    fn preserves_signed_arbitrary_precision_usage_counters() {
        let json = concat!(
            r#"{"ttft_ms":12.5,"prompt_tokens":-340282366920938463463374607431768211456,"#,
            r#""tokens":340282366920938463463374607431768211456}"#
        );
        let metrics: InferenceMetrics =
            serde_json::from_str(json).expect("large signed counters must deserialize");
        assert_eq!(
            metrics
                .prompt_tokens
                .as_ref()
                .expect("prompt count must exist")
                .to_string(),
            "-340282366920938463463374607431768211456"
        );
        assert_eq!(
            metrics
                .tokens
                .as_ref()
                .expect("token count must exist")
                .to_string(),
            "340282366920938463463374607431768211456"
        );
        let encoded = serde_json::to_string(&metrics).expect("metrics must serialize");
        let decoded: InferenceMetrics =
            serde_json::from_str(&encoded).expect("metrics must round-trip");
        assert_eq!(decoded, metrics);
    }

    #[test]
    fn completion_result_keeps_large_usage_counters() {
        let json = concat!(
            r#"{"content":"ok","model":"test","provider":"ollama","#,
            r#""input_tokens":340282366920938463463374607431768211456,"#,
            r#""output_tokens":-340282366920938463463374607431768211456}"#
        );
        let result: CompletionResult =
            serde_json::from_str(json).expect("large result counters must deserialize");
        assert_eq!(
            result
                .input_tokens
                .as_ref()
                .expect("input count must exist")
                .to_string(),
            "340282366920938463463374607431768211456"
        );
        assert_eq!(
            result
                .output_tokens
                .as_ref()
                .expect("output count must exist")
                .to_string(),
            "-340282366920938463463374607431768211456"
        );
    }

    #[test]
    fn computes_tokens_per_second_only_with_positive_generation_time() {
        let metrics = InferenceMetrics {
            generation_ms: Some(2_000.0),
            tokens: Some(serde_json::Number::from(30)),
            ..InferenceMetrics::default()
        };
        assert_eq!(metrics.tokens_per_second(), Some(15.0));

        let invalid = InferenceMetrics {
            generation_ms: Some(0.0),
            tokens: Some(serde_json::Number::from(30)),
            ..InferenceMetrics::default()
        };
        assert_eq!(invalid.tokens_per_second(), None);
    }
}
