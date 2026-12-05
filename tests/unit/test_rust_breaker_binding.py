from nexaro_breaker import RustCircuitBreaker


class Clock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


def test_native_breaker_matches_python_contract():
    clock = Clock()
    breaker = RustCircuitBreaker(2, 5.0, clock)

    assert breaker.state == "closed"
    assert breaker.allow() is True
    breaker.failure()
    assert breaker.failures == 1
    breaker.failure()
    assert breaker.state == "open"
    assert breaker.allow() is False

    clock.value += 5.0
    assert breaker.state == "half_open"
    assert breaker.allow() is True
    assert breaker.state == "open"
    assert breaker.allow() is False

    breaker.abandon_probe()
    assert breaker.state == "open"
    clock.value += 5.0
    assert breaker.allow() is True
    breaker.success()
    assert breaker.state == "closed"
    assert breaker.failures == 0


def test_native_breaker_releases_a_probe_after_abandon():
    clock = Clock()
    breaker = RustCircuitBreaker(1, 0.0, clock)
    breaker.failure()

    assert breaker.allow() is True
    assert breaker.allow() is False
    breaker.abandon_probe()
    assert breaker.allow() is True
