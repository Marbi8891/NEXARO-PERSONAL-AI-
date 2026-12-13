"""Limitador de intentos en memoria con ventana deslizante y memoria acotada.

Limitaciones asumidas (ADR-0003): estado por proceso, se reinicia al reiniciar y no se comparte
entre réplicas. Con varias réplicas hay que moverlo a un almacén compartido (p. ej. ElastiCache).
"""

import threading
import time
from collections.abc import Callable


class RateLimiter:
    def __init__(
        self,
        max_attempts: int,
        window_seconds: float,
        max_keys: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._window = window_seconds
        self._max_keys = max_keys
        self._clock = clock
        self._attempts: dict[str, list[float]] = {}
        # Reservas en curso: se cuentan antes de comprobar una contraseña, bajo el mismo lock.
        self._pending: dict[str, dict[int, float]] = {}
        self._next_reservation = 1
        # Al llenarse la tabla con claves activas no se expulsa una clave existente. Se bloquean
        # claves nuevas durante una ventana para evitar que la saturación permita evadir límites.
        self._overflow_until: float | None = None
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> list[float]:
        return [t for t in self._attempts.get(key, []) if now - t < self._window]

    def _recent_pending(self, key: str, now: float) -> dict[int, float]:
        return {
            token: created
            for token, created in self._pending.get(key, {}).items()
            if now - created < self._window
        }

    def _prune_key(self, key: str, now: float) -> None:
        attempts = self._recent(key, now)
        pending = self._recent_pending(key, now)
        if attempts:
            self._attempts[key] = attempts
        else:
            self._attempts.pop(key, None)
        if pending:
            self._pending[key] = pending
        else:
            self._pending.pop(key, None)

    def _tracked_count(self) -> int:
        return len(self._attempts.keys() | self._pending.keys())

    def _prune_all(self, now: float) -> None:
        for key in self._attempts.keys() | self._pending.keys():
            self._prune_key(key, now)
        if self._overflow_until is not None and (
            now >= self._overflow_until or self._tracked_count() < self._max_keys
        ):
            self._overflow_until = None

    def _deny_new_key(self, now: float) -> None:
        until = now + self._window
        self._overflow_until = max(self._overflow_until or until, until)

    def is_limited(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            self._prune_all(now)
            attempts = self._attempts.get(key, [])
            pending = self._pending.get(key, {})
            if (
                not attempts
                and not pending
                and (self._overflow_until is not None or self._tracked_count() >= self._max_keys)
            ):
                self._deny_new_key(now)
                return True
            return len(attempts) + len(pending) >= self._max_attempts

    def reserve(self, key: str) -> int | None:
        """Reserva un intento de forma atómica; devuelve None si la clave está bloqueada.

        El llamador debe finalizar la reserva con resolve(..., failed=True) cuando la operación
        falla, o failed=False cuando tiene éxito o se aborta antes de comprobar credenciales.
        """
        now = self._clock()
        with self._lock:
            self._prune_all(now)
            known = key in self._attempts or key in self._pending
            if not known and (
                self._overflow_until is not None or self._tracked_count() >= self._max_keys
            ):
                self._deny_new_key(now)
                return None
            attempts = self._attempts.get(key, [])
            pending = self._pending.get(key, {})
            if len(attempts) + len(pending) >= self._max_attempts:
                return None
            token = self._next_reservation
            self._next_reservation += 1
            self._pending.setdefault(key, {})[token] = now
            return token

    def resolve(self, key: str, reservation: int, *, failed: bool) -> bool:
        """Finaliza una reserva. Los fallos pasan a la ventana; éxitos liberan el hueco."""
        now = self._clock()
        with self._lock:
            pending = self._pending.get(key)
            if pending is None or reservation not in pending:
                return False
            del pending[reservation]
            if not pending:
                self._pending.pop(key, None)
            if failed:
                attempts = self._recent(key, now)
                attempts.append(now)
                self._attempts[key] = attempts
            self._prune_key(key, now)
            self._prune_all(now)
            return True

    def record(self, key: str) -> None:
        """Registra un fallo no reservado, sin expulsar claves activas para hacer hueco."""
        now = self._clock()
        with self._lock:
            self._prune_all(now)
            known = key in self._attempts or key in self._pending
            if not known and (
                self._overflow_until is not None or self._tracked_count() >= self._max_keys
            ):
                self._deny_new_key(now)
                return
            attempts = self._recent(key, now)
            attempts.append(now)
            self._attempts[key] = attempts

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
            self._prune_all(self._clock())

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()
            self._pending.clear()
            self._overflow_until = None

    def tracked_keys(self) -> int:
        with self._lock:
            self._prune_all(self._clock())
            return self._tracked_count()

    def _evict(self, now: float) -> None:
        """Limpia solo entradas caducadas; las claves activas nunca se expulsan."""
        self._prune_all(now)
