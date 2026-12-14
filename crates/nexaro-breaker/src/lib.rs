//! Deterministic circuit-breaker state machine matching the Python AI Gateway contract.
//!
//! The caller supplies monotonic time in seconds. This crate has no clock, async runtime,
//! provider, network, or configuration dependency. Mutable access serializes state transitions;
//! callers sharing a breaker across tasks must provide their own synchronization.
//!
//! The `*_with` variants take a fallible clock and call it only on the paths where the
//! Python reference reads its clock, so adapters can reproduce its clock semantics exactly.

use std::convert::Infallible;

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
    pub fn new(threshold: u32, cooldown_seconds: f64) -> Result<Self, &'static str> {
        if threshold == 0 {
            return Err("threshold must be >= 1");
        }
        Ok(Self {
            threshold,
            cooldown_seconds,
            failures: 0,
            opened_at: None,
            probe_in_flight: false,
        })
    }

    pub fn failures(&self) -> u32 {
        self.failures
    }

    /// Inspect state without consuming the half-open probe.
    pub fn state(&self, now: f64) -> State {
        let Ok(state) = self.state_with(|| Ok::<_, Infallible>(now));
        state
    }

    /// Like [`Self::state`], but reads the clock only when the decision depends on time:
    /// the circuit is open and no probe is in flight. Mirrors the Python reference.
    pub fn state_with<E>(&self, now: impl FnOnce() -> Result<f64, E>) -> Result<State, E> {
        let Some(opened_at) = self.opened_at else {
            return Ok(State::Closed);
        };
        // Match Python's observable state: once the half-open probe is admitted,
        // the breaker reports Open until that probe succeeds or fails.
        if self.probe_in_flight {
            return Ok(State::Open);
        }
        Ok(if now()? - opened_at >= self.cooldown_seconds {
            State::HalfOpen
        } else {
            State::Open
        })
    }

    /// Permit normal traffic while closed, or exactly one probe after the cooldown.
    pub fn allow(&mut self, now: f64) -> bool {
        let Ok(allowed) = self.allow_with(|| Ok::<_, Infallible>(now));
        allowed
    }

    /// Like [`Self::allow`], reading the clock only while open without a probe in flight.
    /// A clock error leaves the breaker unchanged.
    pub fn allow_with<E>(&mut self, now: impl FnOnce() -> Result<f64, E>) -> Result<bool, E> {
        Ok(match self.state_with(now)? {
            State::Closed => true,
            State::Open => false,
            // state_with only reports HalfOpen when no probe is in flight.
            State::HalfOpen => {
                self.probe_in_flight = true;
                true
            }
        })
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
        let Ok(()) = self.abandon_probe_with(|| Ok::<_, Infallible>(now));
    }

    /// Like [`Self::abandon_probe`], reading the clock only when a probe is in flight.
    ///
    /// The probe is released before the clock is read, so a clock error frees the probe
    /// but keeps the previous `opened_at`. This is the Python reference behaviour
    /// (`self._probe_in_flight = False` precedes `self._clock()`).
    pub fn abandon_probe_with<E>(&mut self, now: impl FnOnce() -> Result<f64, E>) -> Result<(), E> {
        if self.probe_in_flight {
            self.probe_in_flight = false;
            self.opened_at = Some(now()?);
        }
        Ok(())
    }

    /// Count an availability failure and open (or reopen) the circuit at the threshold.
    pub fn failure(&mut self, now: f64) {
        let Ok(()) = self.failure_with(|| Ok::<_, Infallible>(now));
    }

    /// Like [`Self::failure`], reading the clock only when the threshold is reached.
    ///
    /// The failure is counted before the clock is read, so a clock error keeps the
    /// incremented counter but does not open the circuit. This is the Python reference
    /// behaviour (`self._failures += 1` precedes `self._clock()`).
    pub fn failure_with<E>(&mut self, now: impl FnOnce() -> Result<f64, E>) -> Result<(), E> {
        self.failures = self.failures.saturating_add(1);
        if self.failures >= self.threshold {
            self.opened_at = Some(now()?);
            self.probe_in_flight = false;
        }
        Ok(())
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
            let mut breaker = CircuitBreaker::new(case.threshold, case.cooldown_seconds)
                .expect("positive threshold");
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
        let mut breaker =
            CircuitBreaker::new(1, 0.0).expect("positive threshold");
        breaker.failure(10.0);
        assert!(breaker.allow(10.0));
        assert!(!breaker.allow(10.0));
        assert_eq!(breaker.state(10.0), State::Open);
    }

    #[test]
    fn rejects_zero_threshold() {
        assert!(CircuitBreaker::new(0, 30.0).is_err());
    }

    /// Clock that counts reads and returns a fixed value or an error.
    fn counting(
        calls: &std::cell::Cell<u32>,
        value: Result<f64, ()>,
    ) -> impl FnOnce() -> Result<f64, ()> + '_ {
        move || {
            calls.set(calls.get() + 1);
            value
        }
    }

    #[test]
    fn lazy_clock_is_read_only_where_python_reads_it() {
        let calls = std::cell::Cell::new(0);
        let mut breaker =
            CircuitBreaker::new(2, 30.0).expect("positive threshold");

        // Closed: no reads for state, allow, abandon, or a failure below threshold.
        assert_eq!(
            breaker.state_with(counting(&calls, Ok(0.0))),
            Ok(State::Closed)
        );
        assert_eq!(breaker.allow_with(counting(&calls, Ok(0.0))), Ok(true));
        assert_eq!(
            breaker.abandon_probe_with(counting(&calls, Ok(0.0))),
            Ok(())
        );
        assert_eq!(breaker.failure_with(counting(&calls, Ok(0.0))), Ok(()));
        assert_eq!(calls.get(), 0);

        // Threshold reached: one read.
        assert_eq!(breaker.failure_with(counting(&calls, Ok(100.0))), Ok(()));
        assert_eq!(calls.get(), 1);

        // Open without probe: state and allow read once each.
        assert_eq!(
            breaker.state_with(counting(&calls, Ok(130.0))),
            Ok(State::HalfOpen)
        );
        assert_eq!(breaker.allow_with(counting(&calls, Ok(130.0))), Ok(true));
        assert_eq!(calls.get(), 3);

        // Probe in flight: state and allow do not read; abandon reads once.
        assert_eq!(
            breaker.state_with(counting(&calls, Ok(130.0))),
            Ok(State::Open)
        );
        assert_eq!(breaker.allow_with(counting(&calls, Ok(130.0))), Ok(false));
        assert_eq!(calls.get(), 3);
        assert_eq!(
            breaker.abandon_probe_with(counting(&calls, Ok(131.0))),
            Ok(())
        );
        assert_eq!(calls.get(), 4);
        assert_eq!(breaker.state(160.0), State::Open);
        assert_eq!(breaker.state(161.0), State::HalfOpen);
    }

    #[test]
    fn clock_errors_leave_state_as_python_does() {
        let calls = std::cell::Cell::new(0);
        let mut breaker = CircuitBreaker::new(2, 30.0).expect("positive threshold");
        breaker.failure(0.0);

        // The failure is counted before the clock is read, but the circuit stays closed.
        assert_eq!(breaker.failure_with(counting(&calls, Err(()))), Err(()));
        assert_eq!(breaker.failures(), 2);
        assert_eq!(breaker.state(0.0), State::Closed);

        breaker.failure(10.0);
        assert_eq!(breaker.allow_with(counting(&calls, Err(()))), Err(()));
        assert!(breaker.allow(40.0));
        // A failing clock releases the probe but keeps the previous opening time (10.0).
        assert_eq!(
            breaker.abandon_probe_with(counting(&calls, Err(()))),
            Err(())
        );
        assert_eq!(breaker.state(39.0), State::Open);
        assert_eq!(breaker.state(40.0), State::HalfOpen);
        assert!(breaker.allow(40.0));
    }

    #[test]
    fn success_resets_failures_and_closes_the_circuit() {
        let mut breaker =
            CircuitBreaker::new(3, 30.0).expect("positive threshold");
        breaker.failure(10.0);
        breaker.failure(11.0);
        breaker.success();
        assert_eq!(breaker.failures(), 0);
        assert_eq!(breaker.state(11.0), State::Closed);
        assert!(breaker.allow(11.0));
    }
}
