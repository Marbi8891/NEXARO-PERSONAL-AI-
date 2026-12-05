//! Advanced deterministic routing port with a coarse JSON boundary.
use regex::{Regex, RegexBuilder};
use serde_json::{Value, json};
use std::cmp::Reverse;
use std::collections::HashMap;
use std::sync::OnceLock;

fn rx(pattern: &str) -> Regex {
    RegexBuilder::new(pattern)
        .case_insensitive(true)
        .build()
        .expect("static regex")
}

fn patterns() -> &'static [(&'static str, Regex)] {
    static PATTERNS: OnceLock<Vec<(&'static str, Regex)>> = OnceLock::new();
    PATTERNS.get_or_init(|| {
        vec![
            (
                "coding",
                rx(r"\x60{3}|\b(code|c[oó]digo|coding|program(?:a|ar|aci[oó]n|ming)?|python|javascript|typescript|java|sql|html|css|bug|debug|depura(?:r)?|traceback|script|funci[oó]n|function|api|regex|terminal|powershell|docker|git|linux)\b"),
            ),
            (
                "writing",
                rx(r"\b(write|rewrite|redact[ae]?|redactar|draft|borrador|email|correo|carta|letter|art[ií]culo|article|essay|ensayo|resume|resumir|resumen|summary|summarize|traduc(?:e|ir)|translate|corrige el texto|proofread|tono|tone)\b"),
            ),
            (
                "reasoning",
                rx(r"\b(analy[sz]e|analysis|anali[zc]a(?:r)?|an[aá]lisis|compar(?:e|a|ar)|eval[uú]a(?:r)?|evaluate|razona(?:r|miento)?|reason|estrategia|strategy|arquitectura|architecture|trade-?offs|pros y contras|pros and cons|decisi[oó]n|decision|investiga(?:r)?|research|auditor[ií]a|audit|diseña(?:r)?|design)\b"),
            ),
        ]
    })
}

fn classify(message: &str) -> &'static str {
    patterns()
        .iter()
        .find(|(_, pattern)| pattern.is_match(message))
        .map(|(task, _)| *task)
        .unwrap_or("general")
}

fn complexity(message: &str) -> &'static str {
    static SIGNAL: OnceLock<Regex> = OnceLock::new();
    static CONNECTORS: OnceLock<Regex> = OnceLock::new();
    let signal = SIGNAL.get_or_init(|| {
        rx(r"\b(architecture|arquitectura|refactor|migrate|migrar|audit|auditor[ií]a|security|seguridad|integrate|integrar|compare|comparar|trade-?offs|end-to-end|completo|completa|production|producci[oó]n|multi-?step|varios archivos|multiple files|plan de implementaci[oó]n)\b")
    });
    let connectors = CONNECTORS.get_or_init(|| rx(r"\b(and|y|además|also|then|después|luego)\b"));
    let words = message.split_whitespace().count();
    let mut score = 0;
    if words >= 120 {
        score += 1;
    }
    if words >= 350 {
        score += 1;
    }
    if connectors.find_iter(message).count() >= 3 {
        score += 1;
    }
    if message.matches("```").count() >= 2 || message.chars().count() >= 5000 {
        score += 1;
    }
    if signal.is_match(message) {
        score += 1;
    }
    match score {
        0 => "low",
        1 => "medium",
        2..=3 => "high",
        _ => "very_high",
    }
}

fn family(name: &str) -> String {
    name.split_once(':')
        .map_or(name, |(base, _)| base)
        .to_lowercase()
}

fn key(name: &str) -> String {
    let normalized = name.to_lowercase();
    if normalized.contains(':') {
        normalized
    } else {
        format!("{normalized}:latest")
    }
}

fn model_names(value: &Value) -> Vec<String> {
    value
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| {
            item.as_str()
                .map(str::to_owned)
                .or_else(|| item.get("name").and_then(Value::as_str).map(str::to_owned))
        })
        .collect()
}

pub fn route(input: &Value) -> Result<Value, String> {
    let message = input
        .get("message")
        .and_then(Value::as_str)
        .ok_or("message must be a string")?;
    let task = match input.get("task_override") {
        None | Some(Value::Null) => classify(message),
        Some(value) => {
            let task = value
                .as_str()
                .ok_or("task_override must be a string or null")?;
            if !matches!(task, "coding" | "writing" | "reasoning" | "general") {
                return Err(format!("unsupported task: {task}"));
            }
            task
        }
    };
    let complexity = complexity(message);
    let installed = model_names(input.get("installed").ok_or("installed is required")?);
    let metadata_items = input
        .get("model_metadata")
        .and_then(Value::as_array)
        .filter(|items| !items.is_empty())
        .cloned()
        .or_else(|| input.get("installed").and_then(Value::as_array).cloned())
        .unwrap_or_default();
    let mut metadata: HashMap<String, Value> = HashMap::new();
    for item in metadata_items {
        if let Some(name) = item.get("name").and_then(Value::as_str) {
            metadata.insert(key(name), item);
        }
    }
    let supports = |name: &str| {
        let capabilities = metadata
            .get(&key(name))
            .and_then(|item| item.get("capabilities"))
            .and_then(Value::as_array);
        capabilities.is_none_or(|values| {
            values.is_empty()
                || values
                    .iter()
                    .any(|value| value.as_str() == Some("completion"))
        })
    };
    let chat_models: Vec<String> = installed
        .iter()
        .filter(|name| supports(name))
        .cloned()
        .collect();

    if let Some(override_model) = input
        .get("overrides")
        .and_then(Value::as_object)
        .and_then(|overrides| overrides.get(task))
        .and_then(Value::as_str)
    {
        if installed
            .iter()
            .any(|name| key(name) == key(override_model))
            && supports(override_model)
        {
            let mut candidates = vec![override_model.to_owned()];
            candidates.extend(
                chat_models
                    .iter()
                    .filter(|name| name.as_str() != override_model)
                    .cloned(),
            );
            candidates.truncate(8);
            return Ok(json!({
                "task": task,
                "complexity": complexity,
                "model": override_model,
                "fallback": false,
                "reason": "Modelo configurado para esta tarea.",
                "candidates": candidates
            }));
        }
    }

    let preferences: &[&str] = match (task, complexity == "high" || complexity == "very_high") {
        ("coding", _) => &[
            "qwen2.5-coder",
            "deepseek-coder",
            "codellama",
            "qwen2.5",
            "gemma3",
        ],
        ("writing", true) => &["gemma3", "llama3.2", "qwen2.5"],
        ("writing", false) => &["llama3.2", "gemma3", "qwen2.5"],
        ("reasoning", _) => &["gemma3", "qwen2.5", "llama3.2"],
        ("general", true) => &["gemma3", "qwen2.5", "llama3.2"],
        _ => &["qwen2.5", "llama3.2", "gemma3"],
    };
    // Generic chat models may remain alternatives for coding, but they must not
    // silently become the primary coding model when no coding-specialist family
    // is installed. In that case the gateway's configured fallback stays in charge.
    if task == "coding"
        && !chat_models.iter().any(|name| {
            let model_family = family(name);
            matches!(
                model_family.as_str(),
                "qwen2.5-coder" | "deepseek-coder" | "codellama"
            )
        })
    {
        return Ok(json!({
            "task": task,
            "complexity": complexity,
            "model": Value::Null,
            "fallback": true,
            "reason": "No hay un modelo preferido instalado: se usa el configurado.",
            "candidates": []
        }));
    }

    let mut ordered: Vec<String> = Vec::new();
    for preferred in preferences {
        for name in chat_models.iter().filter(|name| family(name) == *preferred) {
            if !ordered.contains(name) {
                ordered.push(name.clone());
            }
        }
    }
    let required_context = 2048usize.max((message.chars().count() + 3) / 4 + 1024);
    ordered.sort_by_key(|name| {
        Reverse({
            let item = metadata.get(&key(name));
            let context = item
                .and_then(|value| value.get("context_length"))
                .and_then(Value::as_u64)
                .map(|value| value as usize);
            let context_fit = i32::from(context.is_none_or(|value| value >= required_context));
            let loaded = i32::from(
                item.and_then(|value| value.get("loaded"))
                    .and_then(Value::as_bool)
                    == Some(true),
            );
            let rank = preferences
                .iter()
                .position(|preferred| family(name) == *preferred)
                .unwrap_or(preferences.len());
            (context_fit, loaded, -(rank as i32))
        })
    });
    let model = ordered.first().cloned();
    ordered.truncate(8);
    let fallback = model.is_none();
    let reason = if fallback {
        "No hay un modelo preferido instalado: se usa el configurado."
    } else {
        "Modelo instalado preferido para esta tarea."
    };
    Ok(json!({
        "task": task,
        "complexity": complexity,
        "model": model,
        "fallback": fallback,
        "reason": reason,
        "candidates": ordered
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn task_and_complexity() {
        assert_eq!(classify("Redacta un script Python"), "coding");
        assert_eq!(complexity("hola"), "low");
        assert_eq!(
            complexity(&format!(
                "architecture {}",
                "compare security production ".repeat(120)
            )),
            "high"
        );
    }

    #[test]
    fn metadata_filters_embeddings_and_prefers_loaded() {
        let value = json!({
            "message": "Corrige este script Python",
            "installed": [
                {"name": "qwen2.5-coder:3b"},
                {"name": "qwen2.5:3b"},
                {"name": "embed:latest"}
            ],
            "model_metadata": [
                {
                    "name": "qwen2.5-coder:3b",
                    "capabilities": ["completion"],
                    "context_length": 8192
                },
                {
                    "name": "qwen2.5:3b",
                    "capabilities": ["completion"],
                    "context_length": 8192,
                    "loaded": true
                },
                {
                    "name": "embed:latest",
                    "capabilities": ["embedding"]
                }
            ],
            "overrides": {}
        });
        let result = route(&value).unwrap();
        assert_eq!(result["model"], "qwen2.5:3b");
        assert_eq!(result["candidates"].as_array().unwrap().len(), 2);
    }
    #[test]
    fn complexity_requires_two_code_fences() {
        assert_eq!(complexity("```python"), "low");
        assert_eq!(complexity("```python\nprint(1)\n```"), "medium");
    }

    #[test]
    fn general_task_uses_python_default_and_high_complexity_preferences() {
        let normal = json!({
            "message": "hola",
            "task_override": "general",
            "installed": ["qwen2.5:latest", "gemma3:latest"]
        });
        assert_eq!(route(&normal).unwrap()["model"], "qwen2.5:latest");

        let high = json!({
            "message": format!("production {}","and ".repeat(120)),
            "task_override": "general",
            "installed": ["qwen2.5:latest", "gemma3:latest"]
        });
        assert_eq!(route(&high).unwrap()["complexity"], "high");
        assert_eq!(route(&high).unwrap()["model"], "gemma3:latest");
    }

    #[test]
    fn empty_metadata_falls_back_to_installed_metadata() {
        let value = json!({
            "message": "hola",
            "task_override": "general",
            "installed": [
                {"name": "qwen2.5:latest", "capabilities": ["completion"]},
                {"name": "llama3.2:latest", "capabilities": ["completion"], "loaded": true}
            ],
            "model_metadata": []
        });
        assert_eq!(route(&value).unwrap()["model"], "llama3.2:latest");
    }
}
