//! Deterministic, local model routing compatible with Python's
//! ai_gateway.router implementation (ADR-0032).
//!
//! This crate has no provider, network, configuration, or runtime dependencies.
//! The caller supplies the installed model names and task-specific overrides.

use regex::{Regex, RegexBuilder};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::OnceLock;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Task {
    Coding,
    Writing,
    Reasoning,
    General,
    Cybersecurity,
    Data,
    Science,
    Research,
}

impl Task {
    pub const ALL: [Self; 8] = [
        Self::Cybersecurity,
        Self::Coding,
        Self::Data,
        Self::Science,
        Self::Research,
        Self::Reasoning,
        Self::Writing,
        Self::General,
    ];

    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Coding => "coding",
            Self::Writing => "writing",
            Self::Reasoning => "reasoning",
            Self::General => "general",
            Self::Cybersecurity => "cybersecurity",
            Self::Data => "data",
            Self::Science => "science",
            Self::Research => "research",
        }
    }

    fn preferences(self) -> &'static [&'static str] {
        match self {
            Self::Cybersecurity => &["qwen2.5", "gemma3", "llama3.2"],
            Self::Coding => &["qwen2.5-coder", "deepseek-coder", "codellama", "qwen2.5"],
            Self::Data => &["qwen2.5-coder", "qwen2.5", "gemma3", "llama3.2"],
            Self::Science => &["qwen2.5", "gemma3", "llama3.2"],
            Self::Research => &["gemma3", "qwen2.5", "llama3.2"],
            Self::Writing => &["llama3.2", "gemma3", "qwen2.5"],
            Self::Reasoning => &["gemma3", "qwen2.5", "llama3.2"],
            Self::General => &["qwen2.5", "llama3.2", "gemma3"],
        }
    }
}

fn patterns() -> &'static [(Task, Regex)] {
    static PATTERNS: OnceLock<Vec<(Task, Regex)>> = OnceLock::new();
    PATTERNS.get_or_init(|| {
        [
            (
                Task::Cybersecurity,
                concat!(
                    r"\b(ciberseguridad|cybersecurity|pentest(?:ing)?|red team|blue team|",
                    r"vulnerabil(?:idad|ity)|exploit|sql injection|sqli|xss|csrf|ssrf|",
                    r"inyección|malware|ransomware|forense|forensics|osint|nmap|",
                    r"wireshark|metasploit|burp suite|owasp|cve-\d{4}-\d+)\b"
                ),
            ),
            (
                Task::Coding,
                concat!(
                    r"\x60{3}|\b(code|c[oó]digo|coding|program(?:a|ar|aci[oó]n|ming)?|",
                    r"python|javascript|typescript|java|sql|html|css|bug|debug|depura(?:r)?|",
                    r"traceback|script|funci[oó]n|function|api|regex|terminal|powershell|",
                    r"docker|git|linux|refactor(?:iza|ing)?|implementa(?:r)?|algoritmo)\b"
                ),
            ),
            (
                Task::Data,
                concat!(
                    r"\b(csv|excel|spreadsheet|dataset|dataframe|pandas|datos|",
                    r"analítica de datos|visualización|dashboard|gráfica|estadística)\b"
                ),
            ),
            (
                Task::Science,
                concat!(
                    r"\b(matemática|matemáticas|cálculo|álgebra|geometría|física|química|",
                    r"biología|ciencia|científico|ecuación|teorema|relatividad|cuántica)\b"
                ),
            ),
            (
                Task::Research,
                concat!(
                    r"\b(investiga(?:r|ción)?|research|fuentes|bibliografía|estado del arte|",
                    r"revisión bibliográfica|paper|artículo científico)\b"
                ),
            ),
            (
                Task::Writing,
                r"\b(write|rewrite|redact[ae]?|redactar|draft|borrador|email|correo|carta|letter|art[ií]culo|article|essay|ensayo|resume|resumir|resumen|summary|summarize|traduc(?:e|ir)|translate|corrige el texto|proofread|tono|tone)\b",
            ),
            (
                Task::Reasoning,
                concat!(
                    r"\b(analy[sz]e|analysis|anali[zc]a(?:r)?|an[aá]lisis|compar(?:e|a|ar)|",
                    r"eval[uú]a(?:r)?|evaluate|razona(?:r|miento)?|reason|estrategia|strategy|",
                    r"arquitectura|architecture|trade-?offs|pros y contras|pros and cons|",
                    r"decisi[oó]n|decision|planifica(?:r)?|valora(?:r)?)\b"
                ),
            ),
        ]
        .into_iter()
        .map(|(task, pattern)| {
            let regex = RegexBuilder::new(pattern)
                .case_insensitive(true)
                .build()
                .expect("router patterns must compile");
            (task, regex)
        })
        .collect()
    })
}

/// Classify a message locally. Code patterns take precedence over writing and reasoning.
pub fn classify_task(message: &str) -> Task {
    for (task, pattern) in patterns() {
        if pattern.is_match(message) {
            return *task;
        }
    }
    Task::General
}

fn family(name: &str) -> String {
    name.split_once(':')
        .map_or(name, |(base, _)| base)
        .to_lowercase()
}

/// Match the gateway's Ollama convention: an untagged name means :latest.
pub fn model_installed(model: &str, installed: &[String]) -> bool {
    let wanted = canonical_model(model);
    installed.iter().any(|name| canonical_model(name) == wanted)
}

fn canonical_model(name: &str) -> String {
    if name.contains(':') {
        name.to_owned()
    } else {
        format!("{name}:latest")
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Routing {
    pub task: Task,
    /// None means use the configured gateway model and its fallback chain.
    pub model: Option<String>,
    pub reason: &'static str,
}

impl Routing {
    pub fn fallback(&self) -> bool {
        self.model.is_none()
    }

    /// Same response shape as Python Routing.to_dict(default_model).
    pub fn to_dict(&self, default_model: &str) -> RoutingView {
        RoutingView {
            task: self.task,
            model: self
                .model
                .clone()
                .unwrap_or_else(|| default_model.to_owned()),
            fallback: self.fallback(),
            reason: self.reason,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct RoutingView {
    pub task: Task,
    pub model: String,
    pub fallback: bool,
    pub reason: &'static str,
}

/// Choose only among installed models. An installed explicit override wins; otherwise the
/// first installed model in the task's preference order wins. No match means gateway fallback.
pub fn select_model(
    message: &str,
    installed: &[String],
    overrides: Option<&HashMap<String, String>>,
    task_override: Option<Task>,
) -> Routing {
    let task = task_override.unwrap_or_else(|| classify_task(message));

    if let Some(configured) = overrides
        .and_then(|values| values.get(task.as_str()))
        .filter(|value| !value.is_empty())
    {
        if model_installed(configured, installed) {
            return Routing {
                task,
                model: Some(configured.clone()),
                reason: "Modelo configurado para esta tarea.",
            };
        }
    }

    for preferred in task.preferences() {
        if let Some(found) = installed.iter().find(|name| family(name) == *preferred) {
            return Routing {
                task,
                model: Some(found.clone()),
                reason: "Modelo instalado preferido para esta tarea.",
            };
        }
    }

    Routing {
        task,
        model: None,
        reason: "No hay un modelo preferido instalado: se usa el configurado.",
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;

    #[derive(Deserialize)]
    struct Fixture {
        classification_cases: Vec<ClassificationCase>,
        selection_cases: Vec<SelectionCase>,
    }

    #[derive(Deserialize)]
    struct ClassificationCase {
        message: String,
        task: Task,
    }

    #[derive(Deserialize)]
    struct SelectionCase {
        message: String,
        installed: Vec<String>,
        overrides: HashMap<String, String>,
        task_override: Option<Task>,
        expected_task: Task,
        expected_model: Option<String>,
        fallback: bool,
        expected_reason: String,
    }

    fn fixture() -> Fixture {
        serde_json::from_str(include_str!(
            "../../../contracts/fixtures/router-cases.json"
        ))
        .expect("shared router fixture must be valid JSON")
    }

    #[test]
    fn classification_matches_shared_python_fixture() {
        for case in fixture().classification_cases {
            assert_eq!(classify_task(&case.message), case.task, "{}", case.message);
        }
    }

    #[test]
    fn model_selection_matches_shared_python_fixture() {
        for case in fixture().selection_cases {
            let routing = select_model(
                &case.message,
                &case.installed,
                Some(&case.overrides),
                case.task_override,
            );
            assert_eq!(routing.task, case.expected_task, "{}", case.message);
            assert_eq!(routing.model, case.expected_model, "{}", case.message);
            assert_eq!(routing.fallback(), case.fallback, "{}", case.message);
            assert_eq!(routing.reason, case.expected_reason, "{}", case.message);
        }
    }

    #[test]
    fn untagged_model_matches_latest_tag() {
        assert!(model_installed("llama3.2", &["llama3.2:latest".to_owned()]));
        assert!(!model_installed(
            "llama3.2:3b",
            &["llama3.2:latest".to_owned()]
        ));
    }

    #[test]
    fn code_precedes_writing_and_reasoning() {
        assert_eq!(
            classify_task("Redacta un script Python para analizar datos"),
            Task::Coding
        );
    }

    #[test]
    fn routing_view_uses_default_model_on_fallback() {
        let routing = select_model("hola", &[], None, None);
        let view = routing.to_dict("configured-model");
        assert_eq!(view.model, "configured-model");
        assert!(view.fallback);
        assert_eq!(view.task, Task::General);
    }
}
