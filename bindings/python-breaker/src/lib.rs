use std::sync::{Mutex, MutexGuard, TryLockError};

use ::nexaro_breaker::{CircuitBreaker, State};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;

/// Python-facing breaker with the same clock semantics as `ai_gateway.breaker.CircuitBreaker`:
/// the clock is read inside the lock and only on the paths where the Python reference reads it.
#[pyclass(name = "RustCircuitBreaker")]
struct PyCircuitBreaker {
    breaker: Mutex<CircuitBreaker>,
    clock: Py<PyAny>,
}

impl PyCircuitBreaker {
    /// Acquire the state lock without deadlocking against the GIL.
    ///
    /// The clock is Python code and runs while the lock is held, so the holder may give up
    /// the GIL. Blocking on the mutex while holding the GIL would then deadlock. Like
    /// `threading.Lock.acquire`, a contended acquisition waits with the GIL released.
    /// The uncontended path is a single `try_lock`.
    fn lock(&self, py: Python<'_>) -> PyResult<MutexGuard<'_, CircuitBreaker>> {
        let mutex = &self.breaker;
        loop {
            match mutex.try_lock() {
                Ok(guard) => return Ok(guard),
                Err(TryLockError::Poisoned(_)) => {
                    return Err(PyRuntimeError::new_err(
                        "Rust circuit breaker lock is poisoned",
                    ));
                }
                Err(TryLockError::WouldBlock) => py.detach(|| drop(mutex.lock())),
            }
        }
    }

    fn now(&self, py: Python<'_>) -> PyResult<f64> {
        self.clock.bind(py).call0()?.extract::<f64>()
    }
}

#[pymethods]
impl PyCircuitBreaker {
    #[new]
    fn new(threshold: u32, cooldown_seconds: f64, clock: Py<PyAny>) -> PyResult<Self> {
        let breaker = CircuitBreaker::new(threshold, cooldown_seconds)
            .map_err(PyValueError::new_err)?;
        Ok(Self {
            breaker: Mutex::new(breaker),
            clock,
        })
    }

    #[getter]
    fn failures(&self, py: Python<'_>) -> PyResult<u32> {
        Ok(self.lock(py)?.failures())
    }

    #[getter]
    fn state(&self, py: Python<'_>) -> PyResult<&'static str> {
        let state = self.lock(py)?.state_with(|| self.now(py))?;
        Ok(match state {
            State::Closed => "closed",
            State::Open => "open",
            State::HalfOpen => "half_open",
        })
    }

    fn allow(&self, py: Python<'_>) -> PyResult<bool> {
        self.lock(py)?.allow_with(|| self.now(py))
    }

    fn success(&self, py: Python<'_>) -> PyResult<()> {
        self.lock(py)?.success();
        Ok(())
    }

    fn failure(&self, py: Python<'_>) -> PyResult<()> {
        self.lock(py)?.failure_with(|| self.now(py))
    }

    fn abandon_probe(&self, py: Python<'_>) -> PyResult<()> {
        self.lock(py)?.abandon_probe_with(|| self.now(py))
    }
}

#[pymodule]
fn nexaro_breaker(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyCircuitBreaker>()?;
    Ok(())
}
