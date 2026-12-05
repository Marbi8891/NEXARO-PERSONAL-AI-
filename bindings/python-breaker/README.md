# Optional Rust circuit breaker binding

This package builds the existing `crates/nexaro-breaker` state machine as an optional
Python extension. It is not a runtime dependency of NEXARO and is not enabled by default.

## Build locally

Requires Rust 1.85+, Python 3.10+, and a virtual environment.

```bash
python -m venv .venv
# Activate the virtual environment before continuing.
python -m pip install "maturin>=1.9.4,<2.0"
cd bindings/python-breaker
maturin develop --release
```

The extension exports `nexaro_breaker.RustCircuitBreaker`. Its constructor accepts the
same threshold, cooldown and monotonic clock callable as the Python implementation.

## Opt-in from the gateway

Pass `optional_rust_breaker_factory` as the gateway's `breaker_factory`. If the native
module cannot be imported or the native breaker cannot be constructed, the factory returns
the Python implementation. The gateway's default remains `CircuitBreaker` from Python.

Runtime errors are not silently switched to Python: doing so could lose the native
implementation's current breaker state. They propagate to the caller for explicit handling.

## Packaging boundary

PyO3 and maturin are isolated in this directory. They are not added to the main Python
runtime requirements or the root project build configuration.
