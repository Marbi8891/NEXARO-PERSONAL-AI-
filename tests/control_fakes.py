"""Docker falso para probar el controller sin tocar contenedores reales.

Simula arranques lentos (N comprobaciones hasta «healthy»), contenedores que nunca quedan sanos,
errores de la API y bloqueos para probar la concurrencia.
"""

from __future__ import annotations

import threading
from typing import Any

from products.control_center.docker_api import DockerError


class FakeDocker:
    def __init__(self, names: list[str]) -> None:
        self.containers: dict[str, dict[str, Any]] = {
            n: {"state": "running", "health": "healthy", "checks_to_healthy": 0} for n in names
        }
        self.calls: list[tuple[str, str]] = []
        self.fail: dict[tuple[str, str], int] = {}  # (acción, nombre) -> estado HTTP
        self.never_healthy: set[str] = set()
        self.unhealthy: set[str] = set()  # el healthcheck agota sus reintentos y falla
        self.crashes: set[str] = set()  # sin healthcheck; el proceso muere tras arrancar
        self.no_restart_policy: set[str] = set()
        self.block: threading.Event | None = None
        self.log_lines: list[dict[str, Any]] = []

    def ping(self) -> bool:
        return True

    def inspect(self, name: str) -> dict[str, Any] | None:
        c = self.containers.get(name)
        if c is None:
            return None
        if c["state"] == "running" and name in self.crashes:
            c.update(state="exited", health=None)
        if c["state"] == "running" and c["health"] == "starting" and name in self.unhealthy:
            c["health"] = "unhealthy"
        if c["state"] == "running" and c["health"] == "starting" and name not in self.never_healthy:
            c["checks_to_healthy"] -= 1
            if c["checks_to_healthy"] <= 0:
                c["health"] = "healthy"
        return {
            "Name": f"/{name}",
            "State": {
                "Status": c["state"],
                "Health": {"Status": c["health"]} if c["health"] else None,
                "StartedAt": "2026-12-07T10:00:00Z",
                "ExitCode": 0,
            },
            "RestartCount": 0,
            "Config": {"Image": "nexaro"},
            "HostConfig": {
                "RestartPolicy": {
                    "Name": "no" if name in self.no_restart_policy else "unless-stopped"
                }
            },
        }

    def _act(self, action: str, name: str) -> None:
        self.calls.append((action, name))
        if self.block is not None:
            self.block.wait(5)
        status = self.fail.get((action, name))
        if status:
            raise DockerError(status, "fallo simulado")

    def start(self, name: str) -> None:
        self._act("start", name)
        c = self.containers[name]
        c.update(
            state="running",
            health=None if name in self.crashes else "starting",
            checks_to_healthy=2,
        )

    def stop(self, name: str, grace: int = 30) -> None:
        self._act("stop", name)
        self.containers[name].update(state="exited", health=None)

    def restart(self, name: str, grace: int = 30) -> None:
        self._act("restart", name)
        self.containers[name].update(state="running", health="starting", checks_to_healthy=2)

    def stats(self, name: str) -> dict[str, Any]:
        return {
            "cpu_stats": {
                "cpu_usage": {"total_usage": 200},
                "system_cpu_usage": 2000,
                "online_cpus": 4,
            },
            "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 1000},
            "memory_stats": {"usage": 600, "limit": 1000, "stats": {"inactive_file": 100}},
            "pids_stats": {"current": 7},
        }

    def logs(self, name: str, tail: int, since: int | None = None) -> list[dict[str, Any]]:
        return [dict(line) for line in self.log_lines[-tail:]]


class FakeClock:
    """Reloj y espera falsos: `sleep` avanza el reloj sin esperar de verdad."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
