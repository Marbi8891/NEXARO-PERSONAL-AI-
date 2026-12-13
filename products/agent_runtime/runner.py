"""Bucle del motor de ejecuciones (Enterprise M4): un único bucle asíncrono en el proceso del
backend, sin workers externos. Desactivado por defecto (`AGENT_RUNS_ENABLED=false`).

En cada vuelta, y siempre dentro de transacciones de escritura en un hilo (SQLite no bloquea el
event loop):

1. recupera pasos con arrendamiento vencido;
2. cancela ejecuciones fuera de plazo;
3. reclama un paso y lo pasa a su manejador, con tiempo máximo. Un paso cada vez: Ollama en CPU no
   gana nada con más concurrencia.

Los manejadores (`kind` → función asíncrona) los registran el orquestador (M3) y las herramientas
(M6). Un paso sin manejador se bloquea sin ejecutar nada.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from nexaro_core.database import Database, begin_write
from products.agent_runtime import engine
from products.agent_runtime.engine import ClaimedStep, LeaseLostError, StepOutcome

logger = logging.getLogger("nexaro.agent_runs")

Handler = Callable[[ClaimedStep], Awaitable[StepOutcome]]
LEASE_MARGIN_MS = 5_000


class StepFailedError(Exception):
    """Fallo controlado de un manejador. `not_applied=True` solo si es seguro que no hubo efecto."""

    def __init__(self, error_kind: str, *, not_applied: bool = False) -> None:
        super().__init__(error_kind)
        self.error_kind = error_kind
        self.not_applied = not_applied


@dataclass
class Runner:
    database: Database
    handlers: Mapping[str, Handler]
    lease_seconds: int = 300
    poll_seconds: float = 2.0
    owner: str = ""

    def __post_init__(self) -> None:
        if not self.owner:
            self.owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    def _tx(self, fn: Callable[..., object], *args: object, **kwargs: object) -> object:
        with self.database.connect() as db:
            begin_write(db)
            return fn(db, *args, **kwargs)

    async def tick(self) -> bool:
        """Una vuelta. Devuelve True si procesó un paso."""
        await asyncio.to_thread(self._tx, engine.recover_expired)
        await asyncio.to_thread(self._tx, engine.expire_deadlines)
        lease_ms = self.lease_seconds * 1000
        step = await asyncio.to_thread(self._tx, engine.claim_next, self.owner, lease_ms=lease_ms)
        if step is None:
            return False
        assert isinstance(step, ClaimedStep)
        await self._process(step)
        return True

    async def _process(self, step: ClaimedStep) -> None:
        handler = self.handlers.get(step.kind)
        if handler is None:
            await self._close(engine.block_step, step, "no_handler")
            return
        # El manejador acaba antes de que venza su arrendamiento: nadie lo reclama mientras corre.
        timeout = max(1.0, (step.lease_expires_at - engine.now_ms() - LEASE_MARGIN_MS) / 1000)
        try:
            outcome = await asyncio.wait_for(handler(step), timeout=timeout)
        except StepFailedError as error:
            await self._close(
                engine.fail_step, step, error_kind=error.error_kind, not_applied=error.not_applied
            )
        except asyncio.TimeoutError:
            await self._close(engine.fail_step, step, error_kind="timeout", not_applied=False)
        except Exception:
            logger.exception("agent_step_error", extra={"step_id": step.id, "kind": step.kind})
            await self._close(engine.fail_step, step, error_kind="handler_error", not_applied=False)
        else:
            await self._close(engine.complete_step, step, outcome)

    async def _close(
        self, fn: Callable[..., object], step: ClaimedStep, *args: object, **kwargs: object
    ) -> None:
        try:
            await asyncio.to_thread(self._tx, fn, step, *args, **kwargs)
        except LeaseLostError:
            # Cancelado o recuperado mientras corría: su resultado se descarta.
            logger.warning("agent_step_lease_lost", extra={"step_id": step.id})

    async def run(self) -> None:
        logger.info("agent_runs_started", extra={"owner": self.owner})
        while True:
            try:
                worked = await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("agent_runs_tick_error")
                worked = False
            if not worked:
                await asyncio.sleep(self.poll_seconds)
