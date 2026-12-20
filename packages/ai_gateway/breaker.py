"""Cortacircuitos por proveedor: tras varios fallos de disponibilidad seguidos se deja de llamar
al proveedor durante un tiempo, para fallar en el acto en vez de esperar al tiempo de conexión."""

import threading
import time
from collections.abc import Callable
from typing import Literal, Protocol, TypeAlias

State = Literal["closed", "open", "half_open"]


class CircuitBreakerProtocol(Protocol):
    """Contrato estructural consumido por el gateway y sus adaptadores."""

    @property
    def failures(self) -> int: ...

    @property
    def state(self) -> State: ...

    def allow(self) -> bool: ...

    def success(self) -> None: ...

    def failure(self) -> None: ...

    def abandon_probe(self) -> None: ...


BreakerFactory: TypeAlias = Callable[[int, float, Callable[[], float]], CircuitBreakerProtocol]


class CircuitBreaker:
    def __init__(
        self, threshold: int, cooldown_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, int)
            or not 1 <= threshold <= 4_294_967_295
        ):
            raise ValueError("threshold debe estar entre 1 y 4294967295")
        self._threshold = threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False
        self._lock = threading.Lock()

    @property
    def failures(self) -> int:
        with self._lock:
            return self._failures

    @property
    def state(self) -> State:
        """Consulta sin efectos: solo una sonda puede estar en curso."""
        with self._lock:
            if self._opened_at is None:
                return "closed"
            if self._probe_in_flight:
                return "open"
            return "half_open" if self._clock() - self._opened_at >= self._cooldown else "open"

    def allow(self) -> bool:
        """Permite tráfico cerrado o una única sonda tras el cooldown."""
        with self._lock:
            if self._opened_at is None:
                return True
            if self._probe_in_flight:
                return False
            if self._clock() - self._opened_at < self._cooldown:
                return False
            self._probe_in_flight = True
            return True

    def success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    def abandon_probe(self) -> None:
        """Libera una sonda cancelada o no concluyente e inicia un nuevo cooldown."""
        with self._lock:
            if self._probe_in_flight:
                self._probe_in_flight = False
                self._opened_at = self._clock()

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self._threshold:
                self._opened_at = self._clock()
                self._probe_in_flight = False
