"""Clock-read parity between the Python breaker and the optional PyO3 binding.

The Python implementation is the reference contract: it reads the clock only on the
paths that need a timestamp, inside its lock. The native binding must read it under
exactly the same conditions, the same number of times, and must leave the same state
behind when the clock raises.
"""

import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from ai_gateway.breaker import CircuitBreaker

nexaro_breaker = pytest.importorskip(
    "nexaro_breaker", reason="Native extension is built in the dedicated Rust workflow"
)


class ClockError(RuntimeError):
    pass


class RecordingClock:
    """Controlled clock that counts reads and can be told to raise."""

    def __init__(self, now: float) -> None:
        self.now = now
        self.calls = 0
        self.fail = False

    def __call__(self) -> float:
        self.calls += 1
        if self.fail:
            raise ClockError("clock unavailable")
        return self.now


Setup = Callable[[Any, RecordingClock], None]


def _closed(breaker: Any, clock: RecordingClock) -> None:
    pass


def _one_failure_below_threshold(breaker: Any, clock: RecordingClock) -> None:
    breaker.failure()


def _open_cooling(breaker: Any, clock: RecordingClock) -> None:
    breaker.failure()
    breaker.failure()


def _open_cooled(breaker: Any, clock: RecordingClock) -> None:
    _open_cooling(breaker, clock)
    clock.now += 30.0


def _probe_in_flight(breaker: Any, clock: RecordingClock) -> None:
    _open_cooled(breaker, clock)
    assert breaker.allow() is True


SETUPS: dict[str, Setup] = {
    "closed": _closed,
    "closed_below_threshold": _one_failure_below_threshold,
    "open_cooldown_active": _open_cooling,
    "open_cooldown_elapsed": _open_cooled,
    "probe_in_flight": _probe_in_flight,
}


def _call(breaker: Any, op: str) -> object:
    if op == "state":
        return breaker.state
    return getattr(breaker, op)()


# Expected clock reads of the Python reference (threshold=2, cooldown=30).
EXPECTED_READS: dict[tuple[str, str], int] = {
    ("closed", "state"): 0,
    ("closed", "allow"): 0,
    ("closed", "failure"): 0,
    ("closed", "success"): 0,
    ("closed", "abandon_probe"): 0,
    ("closed_below_threshold", "failure"): 1,  # reaches threshold=2
    ("open_cooldown_active", "state"): 1,
    ("open_cooldown_active", "allow"): 1,
    ("open_cooldown_active", "failure"): 1,
    ("open_cooldown_active", "abandon_probe"): 0,
    ("open_cooldown_elapsed", "state"): 1,
    ("open_cooldown_elapsed", "allow"): 1,
    ("open_cooldown_elapsed", "abandon_probe"): 0,
    ("probe_in_flight", "state"): 0,
    ("probe_in_flight", "allow"): 0,
    ("probe_in_flight", "failure"): 1,
    ("probe_in_flight", "abandon_probe"): 1,
    ("probe_in_flight", "success"): 0,
}

OPS = ("state", "allow", "failure", "success", "abandon_probe")
CASES = [(setup, op) for setup in SETUPS for op in OPS]


def _pair() -> tuple[tuple[Any, RecordingClock], tuple[Any, RecordingClock]]:
    py_clock, rs_clock = RecordingClock(1000.0), RecordingClock(1000.0)
    return (
        (CircuitBreaker(2, 30.0, py_clock), py_clock),
        (nexaro_breaker.RustCircuitBreaker(2, 30.0, rs_clock), rs_clock),
    )


def _snapshot(breaker: Any, clock: RecordingClock) -> tuple[object, ...]:
    """Observable state, read with a healthy clock, after the operation under test."""
    clock.fail = False
    return (breaker.failures, breaker.state, clock.now)


@pytest.mark.parametrize(("setup", "op"), CASES)
def test_clock_reads_match_python(setup: str, op: str) -> None:
    (py, py_clock), (rs, rs_clock) = _pair()
    SETUPS[setup](py, py_clock)
    SETUPS[setup](rs, rs_clock)
    py_clock.calls = rs_clock.calls = 0

    py_result, rs_result = _call(py, op), _call(rs, op)

    assert rs_result == py_result
    assert rs_clock.calls == py_clock.calls, f"{setup}.{op}: clock reads differ"
    if (setup, op) in EXPECTED_READS:
        assert py_clock.calls == EXPECTED_READS[setup, op]
    assert _snapshot(rs, rs_clock) == _snapshot(py, py_clock)


@pytest.mark.parametrize(("setup", "op"), CASES)
def test_clock_failures_match_python(setup: str, op: str) -> None:
    (py, py_clock), (rs, rs_clock) = _pair()
    SETUPS[setup](py, py_clock)
    SETUPS[setup](rs, rs_clock)
    py_clock.fail = rs_clock.fail = True

    outcomes = []
    for breaker in (py, rs):
        try:
            outcomes.append(("ok", _call(breaker, op)))
        except ClockError as error:
            outcomes.append(("raised", str(error)))

    assert outcomes[1] == outcomes[0], f"{setup}.{op}: outcome differs"
    assert _snapshot(rs, rs_clock) == _snapshot(py, py_clock)


def test_clock_values_drive_transitions_identically() -> None:
    """Non-uniform clock values (including a backwards step) give the same decisions."""
    (py, py_clock), (rs, rs_clock) = _pair()
    timeline = [1000.0, 1000.0, 1029.999, 1030.0, 1015.0, 1045.0, 1074.9, 1075.0]
    script = ["failure", "failure", "allow", "allow", "abandon_probe", "allow", "allow", "allow"]
    for now, op in zip(timeline, script, strict=True):
        py_clock.now = rs_clock.now = now
        assert _call(rs, op) == _call(py, op), f"{op}@{now}"
        assert rs.state == py.state
        assert rs.failures == py.failures
    assert rs_clock.calls == py_clock.calls


# --- Concurrency -------------------------------------------------------------------------
# The native binding reads the Python clock while holding its mutex, as the Python reference
# does with threading.Lock. A clock that releases the GIL must not deadlock other callers,
# and only one thread may win the half-open probe.

FACTORIES = {
    "python": CircuitBreaker,
    "native": lambda threshold, cooldown, clock: nexaro_breaker.RustCircuitBreaker(
        threshold, cooldown, clock
    ),
}


class GilReleasingClock:
    """Clock that yields the GIL on every read (time.sleep releases it)."""

    def __init__(self, now: float) -> None:
        self.now = now
        self._lock = threading.Lock()
        self.calls = 0

    def __call__(self) -> float:
        time.sleep(0.0002)
        with self._lock:
            self.calls += 1
        return self.now


def _run_threads(target: Callable[[], None], count: int) -> None:
    threads = [threading.Thread(target=target, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10.0)
    assert not any(thread.is_alive() for thread in threads), "breaker deadlocked"


@pytest.mark.parametrize("impl", FACTORIES)
def test_only_one_concurrent_caller_wins_the_probe(impl: str) -> None:
    for _ in range(50):
        clock = GilReleasingClock(1000.0)
        breaker = FACTORIES[impl](1, 30.0, clock)
        breaker.failure()
        clock.now += 30.0
        barrier = threading.Barrier(8)
        admitted: list[bool] = []
        guard = threading.Lock()

        def contender(
            breaker: Any = breaker,
            barrier: threading.Barrier = barrier,
            admitted: list[bool] = admitted,
            guard: threading.Lock = guard,
        ) -> None:
            barrier.wait()
            result = breaker.allow()
            with guard:
                admitted.append(result)

        _run_threads(contender, 8)
        assert admitted.count(True) == 1
        assert breaker.state == "open"


@pytest.mark.parametrize("impl", FACTORIES)
def test_concurrent_failures_are_all_counted(impl: str) -> None:
    clock = GilReleasingClock(1000.0)
    breaker = FACTORIES[impl](1, 30.0, clock)  # threshold=1: every failure reads the clock

    def hammer() -> None:
        for _ in range(200):
            breaker.failure()

    _run_threads(hammer, 8)
    assert breaker.failures == 1600
    assert clock.calls == 1600
