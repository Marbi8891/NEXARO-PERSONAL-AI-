from concurrent.futures import ThreadPoolExecutor

from nexaro_core.security import RateLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(clock: Clock, max_keys: int = 100) -> RateLimiter:
    return RateLimiter(max_attempts=3, window_seconds=60, max_keys=max_keys, clock=clock)


def test_limits_after_max_attempts_and_recovers_after_window() -> None:
    clock = Clock()
    limiter = make(clock)
    for _ in range(3):
        assert not limiter.is_limited("k")
        limiter.record("k")
    assert limiter.is_limited("k")

    clock.now += 61
    assert not limiter.is_limited("k")


def test_keys_are_independent_and_clear_resets_one() -> None:
    limiter = make(Clock())
    for _ in range(3):
        limiter.record("a")
    assert limiter.is_limited("a") and not limiter.is_limited("b")
    limiter.clear("a")
    assert not limiter.is_limited("a")


def test_memory_is_bounded_prunes_stale_and_fails_closed_for_new_keys() -> None:
    clock = Clock()
    limiter = make(clock, max_keys=3)
    limiter.record("old")
    clock.now += 61  # 'old' caduca y se elimina antes de admitir claves nuevas
    for key in ("a", "b", "c"):
        limiter.record(key)
    assert limiter.tracked_keys() == 3
    # La tabla está llena de claves activas: una identidad desconocida se bloquea, no expulsa
    # un contador existente para abrir una vía de evasión.
    assert limiter.is_limited("old")
    clock.now += 61
    assert not limiter.is_limited("old")


def test_active_keys_are_not_evicted_when_capacity_is_full() -> None:
    clock = Clock()
    limiter = make(clock, max_keys=2)
    for _ in range(3):
        limiter.record("first")
    clock.now += 1
    limiter.record("second")
    clock.now += 1

    # No expulsa la clave activa "first"; bloquea claves nuevas durante la ventana.
    limiter.record("third")
    assert limiter.tracked_keys() == 2
    assert limiter.is_limited("first")
    assert not limiter.is_limited("second")
    assert limiter.is_limited("third")

    clock.now += 61
    assert not limiter.is_limited("third")


def test_reservations_atomically_bound_concurrent_attempts() -> None:
    limiter = make(Clock())

    with ThreadPoolExecutor(max_workers=12) as pool:
        reservations = list(pool.map(lambda _: limiter.reserve("account"), range(12)))

    accepted = [item for item in reservations if item is not None]
    assert len(accepted) == 3
    assert limiter.is_limited("account")
    for reservation in accepted:
        assert limiter.resolve("account", reservation, failed=True)
    assert limiter.is_limited("account")


def test_successful_reservation_is_released_without_counting_a_failure() -> None:
    limiter = make(Clock())

    reservation = limiter.reserve("account")
    assert reservation is not None
    assert not limiter.is_limited("account")
    assert limiter.resolve("account", reservation, failed=False)
    assert not limiter.is_limited("account")
    assert limiter.reserve("account") is not None
