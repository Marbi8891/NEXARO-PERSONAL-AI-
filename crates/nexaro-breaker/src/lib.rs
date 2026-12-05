//! Deterministic circuit-breaker state machine matching the Python AI Gateway contract.
//!
//! The caller supplies monotonic time in seconds. This crate has no clock, async runtime,
//! provider, network, or configuration dependency. Mutable access serializes state transitions;
//! callers sharing a breaker across tasks must provide their own synchronization.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum State {
    Closed,
    Open,
    HalfOpen,
}

#[derive(Debug, Clone)]
pub struct CircuitBreaker {
    threshold: u32,
    cooldown_seconds: f64,
    failures: u32,
    opened_at: Option<f64>,
    probe_in_flight: bool,
}

impl CircuitBreaker {
    /// Create a breaker. Policy values are supplied by the caller.
    pub fn new(threshold: u32, cooldown_seconds: f64) -> Self {
        Self {
            threshold,
            cooldown_seconds,
            failures: 0,
            opened_at: None,
            probe_in_flight: false,
        }
    }

    pub fn failures(&self) -> u32 {
        self.failures
    }

    /// Inspect state without consuming the half-open probe.
    pub fn state(&self, now: f64) -> State {
        // Match Python's observable state: once the half-open probe is admitted,
        // the breaker reports Open until that probe succeeds or fails.
        if self.probe_in_flight {
            return State::Open;
        }
        match self.opened_at {
            None => State::Closed,
            Some(opened_at) if now - opened_at >= self.cooldown_seconds => State::HalfOpen,
            Some(_) => State::Open,
        }
    }

    /// Permit normal traffic while closed, or exactly one probe after the cooldown.
    pub fn allow(&mut self, now: f64) -> bool {
        match self.state(now) {
            State::Closed => true,
            State::Open => false,
            State::HalfOpen if !self.probe_in_flight => {
                self.probe_in_flight = true;
                true
            }
            State::HalfOpen => false,
        }
    }

    /// A successful provider response closes the circuit and clears its failure count.
    pub fn success(&mut self) {
        self.failures = 0;
        self.opened_at = None;
        self.probe_in_flight = false;
    }

    /// Release a cancelled or inconclusive probe and restart the cooldown without
    /// counting a provider availability failure.
    pub fn abandon_probe(&mut self, now: f64) {
        if self.probe_in_flight {
            self.probe_in_flight = false;
            self.opened_at = Some(now);
        }
    }

    /// Count an availability failure and open (or reopen) the circuit at the threshold.
    pub fn failure(&mut self, now: f64) {
        self.failures = self.failures.saturating_add(1);
        if self.failures >= self.threshold {
            self.opened_at = Some(now);
            self.probe_in_flight = false;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;

    #[derive(Deserialize)]
    struct Fixture {
        cases: Vec<Case>,
    }

    #[derive(Deserialize)]
    struct Case {
        name: String,
        threshold: u32,
        cooldown_seconds: f64,
        initial_time: f64,
        actions: Vec<Action>,
    }

    #[derive(Deserialize)]
    struct Action {
        op: String,
        #[serde(default)]
        seconds: f64,
        expected: Option<serde_json::Value>,
    }

    fn fixture() -> Fixture {
        serde_json::from_str(include_str!(
            "../../../contracts/fixtures/breaker-cases.json"
        ))
        .expect("shared breaker fixture must be valid JSON")
    }

    #[test]
    fn state_transitions_match_shared_python_fixture() {
        for case in fixture().cases {
            let mut now = case.initial_time;
            let mut breaker = CircuitBreaker::new(case.threshold, case.cooldown_seconds);
            for (index, action) in case.actions.iter().enumerate() {
                let actual = match action.op.as_str() {
                    "advance" => {
                        now += action.seconds;
                        None
                    }
                    "allow" => Some(serde_json::Value::Bool(breaker.allow(now))),
                    "failure" => {
                        breaker.failure(now);
                        None
                    }
                    "success" => {
                        breaker.success();
                        None
                    }
                    "abandon" => {
                        breaker.abandon_probe(now);
                        None
                    }
                    "state" => Some(serde_json::Value::String(
                        match breaker.state(now) {
                            State::Closed => "closed",
                            State::Open => "open",
                            State::HalfOpen => "half_open",
                        }
                        .to_owned(),
                    )),
                    other => panic!("unknown fixture action {other}"),
                };
                if let Some(expected) = &action.expected {
                    assert_eq!(
                        actual.as_ref(),
                        Some(expected),
                        "{} action {index}",
                        case.name
                    );
                }
            }
        }
    }

    #[test]
    fn a_half_open_probe_is_consumed_once_even_with_zero_cooldown() {
        let mut breaker = CircuitBreaker::new(1, 0.0);
        breaker.failure(10.0);
        assert!(breaker.allow(10.0));
        assert!(!breaker.allow(10.0));
        assert_eq!(breaker.state(10.0), State::Open);
    }

    #[test]
    fn success_resets_failures_and_closes_the_circuit() {
        let mut breaker = CircuitBreaker::new(3, 30.0);
        breaker.failure(10.0);
        breaker.failure(11.0);
        breaker.success();
        assert_eq!(breaker.failures(), 0);
        assert_eq!(breaker.state(11.0), State::Closed);
        assert!(breaker.allow(11.0));
    }
}
