//! NEXARO Router en Rust (ADR-0049): clasificación por temática con confianza y tareas mixtas,
//! puntuación de candidatos y decisión con coste de cambio de modelo.
//!
//! Es un port de la referencia Python (`ai_gateway.router`). Las reglas (señales, niveles,
//! catálogo declarado y pesos) se leen del MISMO archivo que usa Python,
//! `packages/ai_gateway/router_rules.json`, y los fixtures de
//! `contracts/fixtures/router-cases.json` (generados desde Python) comprueban que ambos deciden
//! igual. Sin red, proveedor ni configuración: el llamante pasa los candidatos.
//!
//! Python decide en producción; este crate no se usa en el gateway salvo en modo sombra.

use regex::{Regex, RegexBuilder};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::OnceLock;

const RULES_JSON: &str = include_str!("../../../packages/ai_gateway/router_rules.json");

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Task {
    Cybersecurity,
    Coding,
    Data,
    Science,
    Research,
    Writing,
    Reasoning,
    General,
}

impl Task {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Cybersecurity => "cybersecurity",
            Self::Coding => "coding",
            Self::Data => "data",
            Self::Science => "science",
            Self::Research => "research",
            Self::Writing => "writing",
            Self::Reasoning => "reasoning",
            Self::General => "general",
        }
    }

    /// Nombre en español para los motivos que ve el usuario.
    pub const fn spanish(self) -> &'static str {
        match self {
            Self::Cybersecurity => "ciberseguridad",
            Self::Coding => "programación",
            Self::Data => "datos",
            Self::Science => "ciencias",
            Self::Research => "investigación",
            Self::Writing => "redacción",
            Self::Reasoning => "razonamiento",
            Self::General => "general",
        }
    }
}

// ---------------------------------------------------------------------------------------------
// Reglas compartidas
// ---------------------------------------------------------------------------------------------

#[derive(Deserialize)]
struct SignalSpec {
    pattern: String,
    weight: u32,
    #[serde(default)]
    bare: bool,
}

#[derive(Deserialize)]
struct CatalogEntry {
    default: String,
    specialties: HashMap<String, String>,
    multimodal: bool,
    reasoning_trace: bool,
    context_window: Option<u64>,
}

#[derive(Deserialize)]
struct WeightsSpec {
    topic: f64,
    quality: f64,
    latency: f64,
    memory: f64,
    cost: f64,
    switch: f64,
}

#[derive(Deserialize)]
struct Defaults {
    weights: WeightsSpec,
    confidence_threshold: f64,
    mixed_ratio: f64,
    mixed_min_score: u32,
    secondary_share: f64,
    ambiguous_share: f64,
    max_params_b: f64,
    max_fallbacks: usize,
}

#[derive(Deserialize)]
struct RulesSpec {
    tasks: Vec<Task>,
    signals: HashMap<Task, Vec<SignalSpec>>,
    levels: HashMap<String, f64>,
    catalog: HashMap<String, serde_json::Value>,
    defaults: Defaults,
}

struct Signal {
    task: Task,
    weight: u32,
    regex: Regex,
    bare: bool,
}

struct Rules {
    tasks: Vec<Task>,
    signals: Vec<Signal>,
    levels: HashMap<String, f64>,
    catalog: HashMap<String, CatalogEntry>,
    defaults: Defaults,
}

/// \w de Python (str) = letras, dígitos y _ (`[\p{L}\p{N}_]`). El crate regex no tiene
/// lookaround: la frontera se consume y el término va en el grupo 1.
const NOT_WORD: &str = r"[^\p{L}\p{N}_]";

fn rules() -> &'static Rules {
    static RULES: OnceLock<Rules> = OnceLock::new();
    RULES.get_or_init(|| {
        let spec: RulesSpec =
            serde_json::from_str(RULES_JSON).expect("router_rules.json must be valid");
        let mut signals = Vec::new();
        for task in &spec.tasks {
            for signal in spec
                .signals
                .get(task)
                .map(Vec::as_slice)
                .unwrap_or_default()
            {
                let pattern = if signal.bare {
                    format!("({})", signal.pattern)
                } else {
                    format!("(?:^|{NOT_WORD})({})(?:{NOT_WORD}|$)", signal.pattern)
                };
                let regex = RegexBuilder::new(&pattern)
                    .case_insensitive(true)
                    .build()
                    .expect("router signal must compile");
                signals.push(Signal {
                    task: *task,
                    weight: signal.weight,
                    regex,
                    bare: signal.bare,
                });
            }
        }
        let catalog = spec
            .catalog
            .into_iter()
            .filter(|(name, _)| !name.starts_with('_'))
            .map(|(name, value)| {
                let entry: CatalogEntry =
                    serde_json::from_value(value).expect("catalog entry must be valid");
                (name, entry)
            })
            .collect();
        Rules {
            tasks: spec.tasks,
            signals,
            levels: spec.levels,
            catalog,
            defaults: spec.defaults,
        }
    })
}

/// Términos distintos (en minúsculas) que encuentra una señal, sin solaparse, como `finditer`
/// de Python con lookarounds: cada búsqueda empieza donde acabó el término anterior.
fn distinct_terms(signal: &Signal, message: &str) -> HashSet<String> {
    let mut terms = HashSet::new();
    let mut at = 0;
    while at <= message.len() {
        let Some(found) = signal.regex.captures_at(message, at) else {
            break;
        };
        let term = found.get(1).expect("signal has one group");
        terms.insert(term.as_str().to_owned());
        at = if term.end() > term.start() {
            term.end()
        } else {
            // Término vacío: avanzar un carácter para no repetir la misma posición.
            message[term.end()..]
                .chars()
                .next()
                .map_or(message.len() + 1, |c| term.end() + c.len_utf8())
        };
        if signal.bare && at > message.len() {
            break;
        }
    }
    terms
}

// ---------------------------------------------------------------------------------------------
// 1. Clasificación
// ---------------------------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Classification {
    pub task: Task,
    pub confidence: f64,
    pub scores: BTreeMap<Task, u32>,
    pub secondary: Option<Task>,
    pub ambiguous: bool,
    pub guess: Option<Task>,
}

fn task_order(task: Task) -> usize {
    rules()
        .tasks
        .iter()
        .position(|t| *t == task)
        .unwrap_or(usize::MAX)
}

pub fn scores(message: &str) -> BTreeMap<Task, u32> {
    // Como Python: minúsculas Unicode completas antes de buscar (ver `_score`).
    let text = message.to_lowercase();
    let mut scores = BTreeMap::new();
    for signal in &rules().signals {
        let count = distinct_terms(signal, &text).len() as u32;
        if count > 0 {
            *scores.entry(signal.task).or_insert(0) += signal.weight * count;
        }
    }
    scores
}

pub fn classify(message: &str, threshold: Option<f64>, task: Option<Task>) -> Classification {
    if let Some(task) = task {
        return Classification {
            task,
            confidence: 1.0,
            scores: BTreeMap::new(),
            secondary: None,
            ambiguous: false,
            guess: None,
        };
    }
    let defaults = &rules().defaults;
    let threshold = threshold.unwrap_or(defaults.confidence_threshold);
    let scores = scores(message);
    if scores.is_empty() {
        return Classification {
            task: Task::General,
            confidence: 1.0,
            scores,
            secondary: None,
            ambiguous: false,
            guess: None,
        };
    }
    let mut ranked: Vec<(Task, u32)> = scores.iter().map(|(t, s)| (*t, *s)).collect();
    ranked.sort_by_key(|(task, score)| (std::cmp::Reverse(*score), task_order(*task)));
    let (top_task, top) = ranked[0];
    let total: u32 = scores.values().sum();
    let confidence = (f64::from(top) / f64::from(total)) * (f64::from(top) / 3.0).min(1.0);
    let secondary = ranked.get(1).and_then(|(task, second)| {
        let enough = *second >= defaults.mixed_min_score
            && f64::from(*second) >= f64::from(top) * defaults.mixed_ratio;
        enough.then_some(*task)
    });
    if confidence < threshold {
        return Classification {
            task: Task::General,
            confidence,
            scores,
            secondary: None,
            ambiguous: true,
            guess: Some(top_task),
        };
    }
    Classification {
        task: top_task,
        confidence,
        scores,
        secondary,
        ambiguous: false,
        guess: None,
    }
}

/// Solo la temática (compatibilidad con ADR-0032).
pub fn classify_task(message: &str) -> Task {
    classify(message, None, None).task
}

// ---------------------------------------------------------------------------------------------
// 2. Candidatos y puntuación
// ---------------------------------------------------------------------------------------------

pub fn family(name: &str) -> String {
    name.split_once(':')
        .map_or(name, |(base, _)| base)
        .to_lowercase()
}

/// Nombre canónico (Ollama: `modelo` es `modelo:latest`).
pub fn model_key(name: &str) -> String {
    if name.contains(':') {
        name.to_owned()
    } else {
        format!("{name}:latest")
    }
}

/// Lo medido de un candidato (lo declarado sale del catálogo compartido).
#[derive(Debug, Clone, Default, Deserialize)]
pub struct Measured {
    pub name: String,
    #[serde(default = "yes")]
    pub available: bool,
    pub context_window: Option<u64>,
    pub parameters_b: Option<f64>,
    pub loaded: Option<bool>,
    pub tokens_per_second: Option<f64>,
    pub cost_per_1k_tokens: Option<f64>,
    #[serde(default)]
    pub quality: HashMap<Task, f64>,
}

const fn yes() -> bool {
    true
}

#[derive(Debug, Clone)]
pub struct ModelProfile {
    pub name: String,
    pub available: bool,
    pub declared: bool,
    pub levels: HashMap<String, String>,
    pub default_level: String,
    pub reasoning_trace: bool,
    pub multimodal: bool,
    pub context_window: Option<u64>,
    pub parameters_b: Option<f64>,
    pub loaded: Option<bool>,
    pub tokens_per_second: Option<f64>,
    pub cost_per_1k_tokens: Option<f64>,
    pub quality: HashMap<Task, f64>,
}

impl ModelProfile {
    /// Perfil con lo declarado de su familia y lo medido. Lo medido manda sobre la ficha.
    pub fn declared(measured: Measured) -> Self {
        let entry = rules().catalog.get(&family(&measured.name));
        Self {
            available: measured.available,
            declared: entry.is_some(),
            levels: entry.map(|e| e.specialties.clone()).unwrap_or_default(),
            default_level: entry.map_or_else(|| "capable".to_owned(), |e| e.default.clone()),
            reasoning_trace: entry.is_some_and(|e| e.reasoning_trace),
            multimodal: entry.is_some_and(|e| e.multimodal),
            context_window: measured
                .context_window
                .or_else(|| entry.and_then(|e| e.context_window)),
            parameters_b: measured.parameters_b,
            loaded: measured.loaded,
            tokens_per_second: measured.tokens_per_second,
            cost_per_1k_tokens: measured.cost_per_1k_tokens,
            quality: measured.quality,
            name: measured.name,
        }
    }

    pub fn level(&self, task: Task) -> &str {
        self.levels
            .get(task.as_str())
            .map_or(self.default_level.as_str(), String::as_str)
    }

    pub fn suitability(&self, task: Task) -> f64 {
        rules().levels[self.level(task)]
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Weights {
    pub topic: f64,
    pub quality: f64,
    pub latency: f64,
    pub memory: f64,
    pub cost: f64,
    pub switch: f64,
}

impl Default for Weights {
    fn default() -> Self {
        let w = &rules().defaults.weights;
        Self {
            topic: w.topic,
            quality: w.quality,
            latency: w.latency,
            memory: w.memory,
            cost: w.cost,
            switch: w.switch,
        }
    }
}

impl Weights {
    /// `"topic=1,switch=0.3"`. Clave desconocida o valor negativo: error.
    pub fn parse(text: &str) -> Result<Self, String> {
        let mut weights = Self::default();
        for part in text.split(',').map(str::trim).filter(|p| !p.is_empty()) {
            let (key, raw) = part.split_once('=').unwrap_or((part, ""));
            let value: f64 = raw
                .trim()
                .parse()
                .map_err(|_| format!("Peso no numérico del router: {}", key.trim()))?;
            if value < 0.0 {
                return Err(format!("Peso negativo del router: {}", key.trim()));
            }
            match key.trim() {
                "topic" => weights.topic = value,
                "quality" => weights.quality = value,
                "latency" => weights.latency = value,
                "memory" => weights.memory = value,
                "cost" => weights.cost = value,
                "switch" => weights.switch = value,
                other => return Err(format!("Peso desconocido del router: {other}")),
            }
        }
        Ok(weights)
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Scored {
    pub model: String,
    pub score: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum DiscardReason {
    Unavailable,
    ReasoningTrace,
    TooLarge,
    Context,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Discarded {
    pub model: String,
    pub reason: DiscardReason,
}

fn components(
    profile: &ModelProfile,
    classification: &Classification,
    current: Option<&str>,
    max_tps: Option<f64>,
    max_params_b: f64,
) -> [f64; 6] {
    let defaults = &rules().defaults;
    let mut topic = profile.suitability(classification.task);
    let (blend, other) = match classification.guess {
        Some(guess) => (defaults.ambiguous_share, Some(guess)),
        None => (defaults.secondary_share, classification.secondary),
    };
    if let Some(other) = other {
        topic = (1.0 - blend) * topic + blend * profile.suitability(other);
    }
    let quality = profile
        .quality
        .get(&classification.task)
        .copied()
        .unwrap_or(0.5);
    let loaded = match profile.loaded {
        None => 0.5,
        Some(true) => 1.0,
        Some(false) => 0.0,
    };
    let speed = match (profile.tokens_per_second, max_tps) {
        (Some(tps), Some(max)) if tps != 0.0 && max != 0.0 => tps / max,
        _ => 0.5,
    };
    let memory = match profile.parameters_b {
        Some(params) if params != 0.0 && max_params_b > 0.0 => {
            1.0 - (params / max_params_b).min(1.0)
        }
        _ => 0.5,
    };
    let cost = match profile.cost_per_1k_tokens {
        Some(cost) if cost != 0.0 => 1.0 / (1.0 + 100.0 * cost),
        _ => 1.0,
    };
    let switch = if current == Some(model_key(&profile.name).as_str()) {
        1.0
    } else {
        0.0
    };
    [
        topic,
        quality,
        0.5 * loaded + 0.5 * speed,
        memory,
        cost,
        switch,
    ]
}

#[derive(Debug, Clone, Default)]
pub struct RankOptions<'a> {
    pub weights: Option<Weights>,
    pub current: Option<&'a str>,
    pub needed_context: Option<u64>,
    pub max_params_b: Option<f64>,
    pub allow: HashSet<String>,
}

/// Candidatos aptos de mayor a menor puntuación (empates: el orden recibido) y descartados.
pub fn rank(
    candidates: &[ModelProfile],
    classification: &Classification,
    options: &RankOptions<'_>,
) -> (Vec<Scored>, Vec<Discarded>) {
    let weights = options.weights.unwrap_or_default();
    let limit = options
        .max_params_b
        .unwrap_or(rules().defaults.max_params_b);
    let current = options.current.map(model_key);
    let mut eligible = Vec::new();
    let mut discarded = Vec::new();
    for profile in candidates {
        let key = model_key(&profile.name);
        let reason = if !profile.available {
            Some(DiscardReason::Unavailable)
        } else if profile.reasoning_trace && !options.allow.contains(&key) {
            Some(DiscardReason::ReasoningTrace)
        } else if profile.parameters_b.is_some_and(|p| p > limit) && !options.allow.contains(&key) {
            Some(DiscardReason::TooLarge)
        } else if let (Some(needed), Some(window)) =
            (options.needed_context, profile.context_window)
        {
            (needed > window).then_some(DiscardReason::Context)
        } else {
            None
        };
        match reason {
            Some(reason) => discarded.push(Discarded {
                model: profile.name.clone(),
                reason,
            }),
            None => eligible.push(profile),
        }
    }
    let max_tps = eligible
        .iter()
        .filter_map(|p| p.tokens_per_second.filter(|t| *t != 0.0))
        .reduce(f64::max);
    let w = [
        weights.topic,
        weights.quality,
        weights.latency,
        weights.memory,
        weights.cost,
        weights.switch,
    ];
    let mut scored: Vec<(usize, Scored)> = eligible
        .iter()
        .enumerate()
        .map(|(index, profile)| {
            let parts = components(profile, classification, current.as_deref(), max_tps, limit);
            // Mismo orden de suma que Python (empieza en 0).
            let score = parts.iter().zip(w).fold(0.0, |acc, (v, w)| acc + w * v);
            (
                index,
                Scored {
                    model: profile.name.clone(),
                    score,
                },
            )
        })
        .collect();
    scored.sort_by(|(ia, a), (ib, b)| b.score.total_cmp(&a.score).then(ia.cmp(ib)));
    (scored.into_iter().map(|(_, s)| s).collect(), discarded)
}

// ---------------------------------------------------------------------------------------------
// 3. Decisión
// ---------------------------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ReasonCode {
    UserPreference,
    Configured,
    Specialist,
    BestMatch,
    Kept,
    Switched,
    AmbiguousKept,
    NoCandidate,
}

impl ReasonCode {
    pub fn text(self, task: Task) -> String {
        let task = task.spanish();
        match self {
            Self::UserPreference => format!("Tu preferencia para {task}."),
            Self::Configured => format!("Modelo configurado para {task}."),
            Self::Specialist => format!("Modelo especializado en {task}."),
            Self::BestMatch => format!("El más adecuado para {task} entre los instalados."),
            Self::Kept => format!(
                "Se mantiene el modelo de la conversación: sirve para {task} y conserva la caché."
            ),
            Self::Switched => format!("Cambio de modelo: es más adecuado para {task}."),
            Self::AmbiguousKept => {
                "Mensaje ambiguo: se mantiene el modelo de la conversación.".to_owned()
            }
            Self::NoCandidate => {
                "No hay un modelo compatible instalado: se usa el configurado.".to_owned()
            }
        }
    }
}

#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Decision {
    pub classification: Classification,
    pub model: Option<String>,
    pub reason_code: ReasonCode,
    pub reason: String,
    pub fallbacks: Vec<String>,
    pub ranking: Vec<Scored>,
    pub discarded: Vec<Discarded>,
}

#[derive(Debug, Clone, Default)]
pub struct RouteOptions<'a> {
    pub task: Option<Task>,
    pub current: Option<&'a str>,
    pub preferences: HashMap<Task, String>,
    pub overrides: HashMap<Task, String>,
    pub weights: Option<Weights>,
    pub threshold: Option<f64>,
    pub needed_context: Option<u64>,
    pub max_params_b: Option<f64>,
    pub max_fallbacks: Option<usize>,
}

fn find<'a>(name: Option<&String>, profiles: &'a [ModelProfile]) -> Option<&'a ModelProfile> {
    let key = model_key(name.filter(|n| !n.is_empty())?);
    profiles.iter().find(|p| model_key(&p.name) == key)
}

/// Decisión de un turno. Precedencia: preferencia del usuario, modelo configurado y mejor
/// puntuación (que incluye el coste de cambiar de modelo).
pub fn route(message: &str, candidates: &[ModelProfile], options: &RouteOptions<'_>) -> Decision {
    let classification = classify(message, options.threshold, options.task);
    let task = classification.task;
    let allow: HashSet<String> = [options.preferences.get(&task), options.overrides.get(&task)]
        .into_iter()
        .flatten()
        .filter(|n| !n.is_empty())
        .map(|n| model_key(n))
        .collect();
    let (ranking, discarded) = rank(
        candidates,
        &classification,
        &RankOptions {
            weights: options.weights,
            current: options.current,
            needed_context: options.needed_context,
            max_params_b: options.max_params_b,
            allow,
        },
    );
    let limit = options
        .max_fallbacks
        .unwrap_or(rules().defaults.max_fallbacks);
    let usable: HashSet<String> = ranking.iter().map(|s| model_key(&s.model)).collect();
    let decide = |model: &str, code: ReasonCode| -> Decision {
        let key = model_key(model);
        Decision {
            classification: classification.clone(),
            model: Some(model.to_owned()),
            reason_code: code,
            reason: code.text(task),
            fallbacks: ranking
                .iter()
                .filter(|s| model_key(&s.model) != key)
                .take(limit)
                .map(|s| s.model.clone())
                .collect(),
            ranking: ranking.clone(),
            discarded: discarded.clone(),
        }
    };
    for (source, code) in [
        (&options.preferences, ReasonCode::UserPreference),
        (&options.overrides, ReasonCode::Configured),
    ] {
        if let Some(wanted) = find(source.get(&task), candidates) {
            if usable.contains(&model_key(&wanted.name)) {
                return decide(&wanted.name, code);
            }
        }
    }
    let Some(best) = ranking.first() else {
        return Decision {
            classification: classification.clone(),
            model: None,
            reason_code: ReasonCode::NoCandidate,
            reason: ReasonCode::NoCandidate.text(task),
            fallbacks: Vec::new(),
            ranking: Vec::new(),
            discarded: discarded.clone(),
        };
    };
    let current = options.current.map(model_key);
    let code = if current.as_deref() == Some(model_key(&best.model).as_str()) {
        if classification.ambiguous {
            ReasonCode::AmbiguousKept
        } else {
            ReasonCode::Kept
        }
    } else if current.is_some() {
        ReasonCode::Switched
    } else if find(Some(&best.model), candidates).is_some_and(|p| p.level(task) == "specialist") {
        ReasonCode::Specialist
    } else {
        ReasonCode::BestMatch
    };
    decide(&best.model, code)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    fn fixture() -> Value {
        serde_json::from_str(include_str!(
            "../../../contracts/fixtures/router-cases.json"
        ))
        .expect("shared router fixture must be valid JSON")
    }

    fn task(value: &Value) -> Option<Task> {
        serde_json::from_value(value.clone()).ok()
    }

    fn close(a: f64, b: f64) -> bool {
        (a - b).abs() <= 1e-12
    }

    #[test]
    fn classification_matches_python_reference() {
        for case in fixture()["classification_cases"].as_array().unwrap() {
            let message = case["message"].as_str().unwrap();
            let result = classify(message, None, None);
            assert_eq!(Some(result.task), task(&case["task"]), "{message}");
            assert!(
                close(result.confidence, case["confidence"].as_f64().unwrap()),
                "{message}: {} != {}",
                result.confidence,
                case["confidence"]
            );
            let expected: BTreeMap<Task, u32> =
                serde_json::from_value(case["scores"].clone()).unwrap();
            assert_eq!(result.scores, expected, "{message}");
            assert_eq!(result.secondary, task(&case["secondary"]), "{message}");
            assert_eq!(result.guess, task(&case["guess"]), "{message}");
            assert_eq!(
                result.ambiguous,
                case["ambiguous"].as_bool().unwrap(),
                "{message}"
            );
        }
    }

    fn task_map(value: &Value) -> HashMap<Task, String> {
        serde_json::from_value(value.clone()).unwrap_or_default()
    }

    #[test]
    fn decisions_match_python_reference() {
        for case in fixture()["decision_cases"].as_array().unwrap() {
            let message = case["message"].as_str().unwrap();
            let candidates: Vec<ModelProfile> =
                serde_json::from_value::<Vec<Measured>>(case["candidates"].clone())
                    .unwrap()
                    .into_iter()
                    .map(ModelProfile::declared)
                    .collect();
            let options = RouteOptions {
                task: task(&case["task"]),
                current: case["current"].as_str(),
                preferences: task_map(&case["preferences"]),
                overrides: task_map(&case["overrides"]),
                weights: case["weights"].as_str().map(|w| Weights::parse(w).unwrap()),
                threshold: case["threshold"].as_f64(),
                needed_context: case["needed_context"].as_u64(),
                max_params_b: None,
                max_fallbacks: case["max_fallbacks"].as_u64().map(|n| n as usize),
            };
            let decision = route(message, &candidates, &options);
            let expected = &case["expected"];
            assert_eq!(
                Some(decision.classification.task),
                task(&expected["task"]),
                "{message}"
            );
            assert_eq!(
                decision.model.as_deref(),
                expected["model"].as_str(),
                "{message}"
            );
            assert_eq!(
                serde_json::to_value(decision.reason_code).unwrap(),
                expected["reason_code"],
                "{message}"
            );
            assert_eq!(
                decision.reason,
                expected["reason"].as_str().unwrap(),
                "{message}"
            );
            let fallbacks: Vec<String> =
                serde_json::from_value(expected["fallbacks"].clone()).unwrap();
            assert_eq!(decision.fallbacks, fallbacks, "{message}");
            let discarded: Vec<(String, String)> =
                serde_json::from_value(expected["discarded"].clone()).unwrap();
            let got: Vec<(String, String)> = decision
                .discarded
                .iter()
                .map(|d| {
                    let reason = serde_json::to_value(d.reason).unwrap();
                    (d.model.clone(), reason.as_str().unwrap().to_owned())
                })
                .collect();
            assert_eq!(got, discarded, "{message}");
            let ranking: Vec<(String, f64)> =
                serde_json::from_value(expected["ranking"].clone()).unwrap();
            assert_eq!(decision.ranking.len(), ranking.len(), "{message}");
            for (got, (model, score)) in decision.ranking.iter().zip(ranking) {
                assert_eq!(got.model, model, "{message}");
                assert!(
                    close(got.score, score),
                    "{message}: {} != {score}",
                    got.score
                );
            }
        }
    }

    #[test]
    fn untagged_model_matches_latest_tag() {
        assert_eq!(model_key("llama3.2"), "llama3.2:latest");
        assert_eq!(model_key("llama3.2:3b"), "llama3.2:3b");
    }

    #[test]
    fn weights_reject_unknown_and_negative_values() {
        assert!((Weights::parse("switch=0.5").unwrap().switch - 0.5).abs() < f64::EPSILON);
        assert!(Weights::parse("speed=1").is_err());
        assert!(Weights::parse("topic=-1").is_err());
    }

    #[test]
    fn adjacent_terms_are_all_counted() {
        // La frontera consumida no debe esconder el término siguiente.
        assert_eq!(scores("python script")[&Task::Coding], 6);
    }
}
