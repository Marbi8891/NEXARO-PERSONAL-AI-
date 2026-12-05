use std::sync::{Mutex, MutexGuard};

use ::nexaro_breaker::{CircuitBreaker, State};
use pyo3::exceptions::PyRuntimeError;
use pyo3::prelude::*;

#[pyclass(name = "RustCircuitBreaker")]
struct PyCircuitBreaker {
    breaker: Mutex<CircuitBreaker>,
    clock: Py<PyAny>,
}

impl PyCircuitBreaker {
    fn lock(&self) -> PyResult<MutexGuard<'_, CircuitBreaker>> {
        self.breaker
            .lock()
            .map_err(|_| PyRuntimeError::new_err("Rust circuit breaker lock is poisoned"))
    }

    fn now(&self, py: Python<'_>) -> PyResult<f64> {
        self.clock.bind(py).call0()?.extract::<f64>()
    }
}

#[pymethods]
impl PyCircuitBreaker {
    #[new]
    fn new(threshold: u32, cooldown_seconds: f64, clock: Py<PyAny>) -> Self {
        Self {
            breaker: Mutex::new(CircuitBreaker::new(threshold, cooldown_seconds)),
            clock,
        }
    }

    #[getter]
    fn failures(&self) -> PyResult<u32> {
        Ok(self.lock()?.failures())
    }

    #[getter]
    fn state(&self, py: Python<'_>) -> PyResult<&'static str> {
        let now = self.now(py)?;
        let state = self.lock()?.state(now);
        Ok(match state {
            State::Closed => "closed",
            State::Open => "open",
            State::HalfOpen => "half_open",
        })
    }

    fn allow(&self, py: Python<'_>) -> PyResult<bool> {
        let now = self.now(py)?;
        Ok(self.lock()?.allow(now))
    }

    fn success(&self) -> PyResult<()> {
        self.lock()?.success();
        Ok(())
    }

    fn failure(&self, py: Python<'_>) -> PyResult<()> {
        let now = self.now(py)?;
        self.lock()?.failure(now);
        Ok(())
    }

    fn abandon_probe(&self, py: Python<'_>) -> PyResult<()> {
        let now = self.now(py)?;
        self.lock()?.abandon_probe(now);
        Ok(())
    }
}

#[pymodule]
fn nexaro_breaker(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyCircuitBreaker>()?;
    Ok(())
}
