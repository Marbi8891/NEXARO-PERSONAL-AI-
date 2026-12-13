"""Cliente mínimo de la API de Docker Engine por socket Unix (solo biblioteca estándar).

Lo usa únicamente el servicio `controller` (ADR-0052). Expone las pocas operaciones que este
necesita, siempre sobre un nombre de contenedor ya validado contra su lista cerrada. No ofrece
crear contenedores, ejecutar comandos (`exec`), montar volúmenes ni tocar imágenes.
"""

from __future__ import annotations

import http.client
import json
import socket
import struct
from typing import Any
from urllib.parse import quote, urlencode

API = "/v1.41"


class DockerError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float) -> None:
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._path)
        self.sock = sock


class DockerClient:
    def __init__(self, socket_path: str = "/var/run/docker.sock") -> None:
        self._socket = socket_path

    def _request(
        self, method: str, path: str, params: dict[str, Any] | None = None, timeout: float = 30.0
    ) -> tuple[int, bytes]:
        url = API + path + (f"?{urlencode(params)}" if params else "")
        connection = _UnixConnection(self._socket, timeout)
        try:
            connection.request(method, url, headers={"Host": "docker"})
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def _json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        timeout: float = 30.0,
        ok: tuple[int, ...] = (200,),
    ) -> Any:
        status, body = self._request(method, path, params, timeout)
        if status not in ok:
            try:
                message = json.loads(body).get("message", "")
            except ValueError:
                message = body[:200].decode(errors="replace")
            raise DockerError(status, message)
        return json.loads(body) if body else None

    @staticmethod
    def _name(name: str) -> str:
        return "/containers/" + quote(name, safe="")

    def ping(self) -> bool:
        status, _ = self._request("GET", "/_ping", timeout=5)
        return status == 200

    def inspect(self, name: str) -> dict[str, Any] | None:
        try:
            data = self._json("GET", self._name(name) + "/json", timeout=10)
        except DockerError as exc:
            if exc.status == 404:
                return None
            raise
        return data if isinstance(data, dict) else None

    def start(self, name: str) -> None:
        self._json("POST", self._name(name) + "/start", timeout=30, ok=(204, 304))

    def stop(self, name: str, grace: int = 30) -> None:
        self._json(
            "POST", self._name(name) + "/stop", {"t": grace}, timeout=grace + 15, ok=(204, 304)
        )

    def restart(self, name: str, grace: int = 30) -> None:
        self._json(
            "POST", self._name(name) + "/restart", {"t": grace}, timeout=grace + 30, ok=(204,)
        )

    def stats(self, name: str) -> dict[str, Any]:
        """Una muestra (stream=false: Docker mide dos veces para calcular el % de CPU)."""
        data = self._json("GET", self._name(name) + "/stats", {"stream": "false"}, timeout=15)
        return data if isinstance(data, dict) else {}

    def logs(self, name: str, tail: int, since: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"stdout": 1, "stderr": 1, "timestamps": 1, "tail": tail}
        if since:
            params["since"] = since
        status, body = self._request("GET", self._name(name) + "/logs", params, timeout=20)
        if status != 200:
            raise DockerError(status, body[:200].decode(errors="replace"))
        return list(_demux(body))


def _demux(body: bytes) -> Any:
    """Salida de `logs` sin TTY: tramas de 8 bytes de cabecera (flujo, tamaño) + datos."""
    offset = 0
    pending: dict[int, str] = {1: "", 2: ""}
    multiplexed = len(body) >= 8 and body[0] in (0, 1, 2) and body[1:4] == b"\x00\x00\x00"
    if not multiplexed:  # contenedor con TTY: texto plano
        for line in body.decode(errors="replace").splitlines():
            yield _line(line, "stdout")
        return
    while offset + 8 <= len(body):
        stream, size = body[offset], struct.unpack(">I", body[offset + 4 : offset + 8])[0]
        chunk = body[offset + 8 : offset + 8 + size].decode(errors="replace")
        offset += 8 + size
        text = pending.get(stream, "") + chunk
        *lines, rest = text.split("\n")
        pending[stream] = rest
        for line in lines:
            yield _line(line, "stderr" if stream == 2 else "stdout")
    for stream, rest in pending.items():
        if rest:
            yield _line(rest, "stderr" if stream == 2 else "stdout")


def _line(line: str, stream: str) -> dict[str, Any]:
    ts, _, text = line.partition(" ")
    if not (len(ts) > 19 and ts[4] == "-" and "T" in ts):
        ts, text = "", line
    return {"ts": ts or None, "stream": stream, "text": text}


def summarize(info: dict[str, Any]) -> dict[str, Any]:
    state = info.get("State", {})
    health = (state.get("Health") or {}).get("Status")
    return {
        "name": info.get("Name", "").lstrip("/"),
        "state": state.get("Status"),
        "health": health,
        "started_at": state.get("StartedAt"),
        "finished_at": state.get("FinishedAt"),
        "exit_code": state.get("ExitCode"),
        "restart_count": info.get("RestartCount"),
        "image": (info.get("Config") or {}).get("Image"),
        "restart_policy": ((info.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name"),
    }


def cpu_memory(stats: dict[str, Any]) -> dict[str, Any]:
    """CPU (% del host, como `docker stats`) y memoria a partir de una muestra de /stats."""
    cpu, pre = stats.get("cpu_stats") or {}, stats.get("precpu_stats") or {}
    cpu_delta = (cpu.get("cpu_usage") or {}).get("total_usage", 0) - (
        pre.get("cpu_usage") or {}
    ).get("total_usage", 0)
    system_delta = cpu.get("system_cpu_usage", 0) - pre.get("system_cpu_usage", 0)
    cpus = (
        cpu.get("online_cpus") or len((cpu.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
    )
    cpu_percent = (
        round(cpu_delta / system_delta * cpus * 100, 1)
        if system_delta > 0 and cpu_delta >= 0
        else None
    )
    memory = stats.get("memory_stats") or {}
    usage = memory.get("usage")
    cache = (memory.get("stats") or {}).get("inactive_file", 0)
    used = usage - cache if isinstance(usage, int) else None
    limit = memory.get("limit")
    return {
        "cpu_percent": cpu_percent,
        "memory_bytes": used,
        "memory_limit_bytes": limit,
        "memory_percent": round(used * 100 / limit, 1) if used is not None and limit else None,
        "pids": (stats.get("pids_stats") or {}).get("current"),
    }
