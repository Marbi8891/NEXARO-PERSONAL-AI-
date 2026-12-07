"""Servicio `controller` del NEXARO Control Center (ADR-0052).

Se arranca con ``python -m products.control_center.controller`` en el contenedor `controller`
(perfil `control` de compose). Es el único componente con el socket de Docker y sobrevive a la
parada del backend; así, apagar NEXARO desde el Control Center no impide volver a arrancarlo.

Interfaces:

- **Backend**: socket Unix en el volumen compartido. Solo uid del backend (``SO_PEERCRED``).
  Operaciones cerradas: status, stats, logs, backups, verify_backup, journal y action.
- **Página de recuperación**: HTTP en el puerto ``CONTROLLER_PORT`` (publicado solo en
  127.0.0.1). Ve el estado y **arranca** la plataforma; nada destructivo. Exige el token de
  ``/state/token`` y un ``Origin`` local.

Garantías de toda acción:
1. Solo servicios de ``CONTROLLER_SERVICES``. Nunca el propio controller.
2. Un único cerrojo: otra acción a la vez responde ``busy``.
3. Timeout por servicio.
4. Se comprueba el resultado real: estado y healthcheck del contenedor.
5. Se informa servicio a servicio de los fallos parciales.
6. Todo queda en el diario ``/state/journal.jsonl``.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import socket
import struct
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from nexaro_core.ipc import MAX_REQUEST_BYTES, PROTOCOL_VERSION, recv_message, send_message
from nexaro_core.ipc import IpcError as ExecutorError
from nexaro_core.observability.logs import scrub
from products.control_center.docker_api import DockerClient, DockerError, cpu_memory, summarize

log = logging.getLogger("nexaro.controller")

MAX_RESPONSE_BYTES = 8 * 1024 * 1024
ACTIONS = ("start", "stop", "restart", "recover", "shutdown", "startup")
_PEERCRED = struct.Struct("3i")
_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class Config:
    socket_path: Path
    peer_uid: int
    services: tuple[str, ...]  # orden de arranque; la parada es en orden inverso
    self_name: str
    state_dir: Path
    port: int
    backups_dir: Path | None
    action_timeout: float
    allowed_origins: frozenset[str] = field(default_factory=frozenset)
    # Sin healthcheck, «en marcha» justo tras arrancar no prueba nada: un proceso que muere al
    # instante aparece `running` unos milisegundos. Se exige seguir en marcha este tiempo.
    settle_seconds: float = 3.0

    @classmethod
    def from_env(cls) -> Config:
        env = os.environ
        services = tuple(
            s.strip()
            for s in env.get("CONTROLLER_SERVICES", "ollama,nexaro-executor,nexaro-backend").split(
                ","
            )
            if s.strip()
        )
        self_name = env.get("CONTROLLER_SELF", "nexaro-controller")
        bad = [s for s in services if not _NAME.fullmatch(s) or s == self_name]
        if bad:
            raise SystemExit(f"CONTROLLER_SERVICES no válido: {bad}")
        port = int(env.get("CONTROLLER_PORT", "8003"))
        backups = env.get("CONTROLLER_BACKUPS_DIR", "/backups")
        return cls(
            socket_path=Path(
                env.get("CONTROLLER_SOCKET", "/run/nexaro-controller/controller.sock")
            ),
            peer_uid=int(env.get("CONTROLLER_PEER_UID", "10001")),
            services=services,
            self_name=self_name,
            state_dir=Path(env.get("CONTROLLER_STATE_DIR", "/state")),
            port=port,
            backups_dir=Path(backups) if backups else None,
            action_timeout=float(env.get("CONTROLLER_ACTION_TIMEOUT", "180")),
            settle_seconds=float(env.get("CONTROLLER_SETTLE_SECONDS", "3")),
            allowed_origins=frozenset(
                env.get(
                    "CONTROLLER_ALLOWED_ORIGINS", f"http://127.0.0.1:{port},http://localhost:{port}"
                ).split(",")
            ),
        )


class Rejected(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Journal:
    """Diario JSONL de acciones; sobrevive a la caída del backend. Rota a 1 MiB."""

    MAX_BYTES = 1024 * 1024

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, entry: dict[str, Any]) -> None:
        line = json.dumps({"ts": _now(), **entry}, ensure_ascii=False) + "\n"
        with self._lock:
            if self.path.exists() and self.path.stat().st_size > self.MAX_BYTES:
                os.replace(self.path, self.path.with_suffix(".jsonl.1"))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)

    def tail(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return []
            lines = self.path.read_text(encoding="utf-8").splitlines()[-limit:]
        entries = []
        for line in reversed(lines):
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
        return entries


class Lifecycle:
    def __init__(
        self,
        config: Config,
        docker: DockerClient,
        journal: Journal,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.docker = docker
        self.journal = journal
        self._lock = threading.Lock()
        self._sleep = sleep
        self._clock = clock
        self.current: dict[str, Any] | None = None

    # --- lectura --------------------------------------------------------------------------

    def _check(self, name: str) -> str:
        if name not in self.config.services:
            raise Rejected("service_not_allowed")
        return name

    def describe(self, name: str) -> dict[str, Any]:
        try:
            info = self.docker.inspect(name)
        except (DockerError, OSError) as exc:
            return {"name": name, "state": "unknown", "health": None, "error": type(exc).__name__}
        if info is None:
            return {"name": name, "state": "missing", "health": None}
        return summarize(info)

    def status(self) -> dict[str, Any]:
        try:
            docker_ok = self.docker.ping()
        except OSError:
            docker_ok = False
        return {
            "docker": docker_ok,
            "services": [self.describe(name) for name in self.config.services],
            "busy": self.current,
            "self": self.config.self_name,
        }

    def stats(self) -> list[dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}

        def one(name: str) -> None:
            try:
                results[name] = {"name": name, **cpu_memory(self.docker.stats(name))}
            except (DockerError, OSError, ValueError):
                results[name] = {"name": name, "cpu_percent": None, "memory_bytes": None}

        threads = [
            threading.Thread(target=one, args=(n,))
            for n in self.config.services
            if self.describe(n).get("state") == "running"
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        return [results.get(n, {"name": n}) for n in self.config.services]

    def logs(self, name: str, tail: int, since: str | None) -> list[dict[str, Any]]:
        self._check(name)
        since_epoch = None
        if since:
            try:
                since_epoch = int(datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp())
            except ValueError:
                raise Rejected("bad_since") from None
        lines = self.docker.logs(name, max(1, min(int(tail), 2000)), since_epoch)
        for line in lines:
            line["text"] = scrub(line["text"])[:4000]
        return lines

    # --- acciones -------------------------------------------------------------------------

    def _wait(self, name: str, want_running: bool, deadline: float) -> dict[str, Any]:
        """Espera el estado real: parado, o en marcha y sano (si tiene healthcheck)."""
        running_since: float | None = None
        while True:
            info = self.describe(name)
            state, health = info.get("state"), info.get("health")
            if want_running and state == "running" and health == "healthy":
                return {**info, "ok": True}
            if want_running and state == "running" and health is None:
                now = self._clock()
                running_since = now if running_since is None else running_since
                if now - running_since >= self.config.settle_seconds:
                    return {**info, "ok": True}
            else:
                running_since = None
            if not want_running and state in ("exited", "created", "missing", "dead"):
                return {**info, "ok": True}
            # `unhealthy` es definitivo (el healthcheck ya agotó sus reintentos tras arrancar):
            # esperar hasta el plazo solo retrasaría el fallo.
            if want_running and state == "running" and health == "unhealthy":
                return {**info, "ok": False, "error": "no_sano"}
            # Parado tras arrancar: sin política de reinicio no volverá solo, así que es definitivo;
            # con política, Docker puede reintentarlo y se espera hasta el plazo.
            no_retry = info.get("restart_policy") in (None, "", "no")
            if (
                want_running
                and state in ("exited", "dead")
                and (no_retry or self._clock() > deadline - 1)
            ):
                return {**info, "ok": False, "error": "no_arranca"}
            if self._clock() >= deadline:
                return {**info, "ok": False, "error": "timeout"}
            self._sleep(1.0)

    def _one(self, action: str, name: str) -> dict[str, Any]:
        deadline = self._clock() + self.config.action_timeout
        started = self._clock()
        try:
            if action == "start":
                self.docker.start(name)
                result = self._wait(name, True, deadline)
            elif action == "stop":
                self.docker.stop(name)
                result = self._wait(name, False, deadline)
            elif action == "restart":
                self.docker.restart(name)
                result = self._wait(name, True, deadline)
            else:  # recover: arranca si está parado; reinicia si está en marcha pero no sano
                info = self.describe(name)
                if info.get("state") == "running" and info.get("health") in (None, "healthy"):
                    result = {**info, "ok": True, "note": "ya estaba sano"}
                elif info.get("state") == "running":
                    self.docker.restart(name)
                    result = self._wait(name, True, deadline)
                else:
                    self.docker.start(name)
                    result = self._wait(name, True, deadline)
        except DockerError as exc:
            result = {
                **self.describe(name),
                "ok": False,
                "error": f"docker {exc.status}: {exc.message[:200]}",
            }
        except OSError as exc:
            result = {
                "name": name,
                "ok": False,
                "error": f"docker no disponible: {type(exc).__name__}",
            }
        result["seconds"] = round(self._clock() - started, 1)
        return result

    def act(self, action: str, service: str | None, actor: str, origin: str) -> dict[str, Any]:
        if action not in ACTIONS:
            raise Rejected("bad_action")
        if action in ("shutdown", "startup"):
            if service:
                raise Rejected("bad_service")
            order = list(self.config.services)
            targets = list(reversed(order)) if action == "shutdown" else order
            single = "stop" if action == "shutdown" else "start"
        else:
            if not service:
                raise Rejected("bad_service")
            targets, single = [self._check(service)], action
        if not self._lock.acquire(blocking=False):
            raise Rejected("busy")
        try:
            self.current = {"action": action, "service": service, "since": _now(), "actor": actor}
            self.journal.write(
                {
                    "event": "requested",
                    "action": action,
                    "service": service,
                    "actor": actor,
                    "origin": origin,
                }
            )
            results = []
            for name in targets:
                result = self._one(single, name)
                results.append(result)
                # Al arrancar en orden, si una dependencia no queda sana se para la cadena.
                if action == "startup" and not result["ok"]:
                    results += [
                        {"name": n, "ok": False, "error": "omitido: falló una dependencia"}
                        for n in targets[len(results) :]
                    ]
                    break
            ok = all(r["ok"] for r in results)
            outcome = {
                "action": action,
                "service": service,
                "ok": ok,
                "partial": not ok and any(r["ok"] for r in results),
                "results": results,
            }
            self.journal.write({"event": "finished", "actor": actor, "origin": origin, **outcome})
            return outcome
        finally:
            self.current = None
            self._lock.release()


# --- backups (solo lectura) -----------------------------------------------------------------


def list_backups(root: Path | None, limit: int = 50) -> list[dict[str, Any]] | None:
    if root is None or not root.is_dir():
        return None
    items = []
    for folder in sorted(
        (p for p in root.iterdir() if p.is_dir() and p.name.startswith("nexaro-")), reverse=True
    )[:limit]:
        manifest_path = folder / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            manifest = None
        size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
        components = [
            n
            for n, f in (
                ("base de datos", "nexaro.db"),
                ("workspaces", "workspaces.tar.gz"),
                ("configuración", "config"),
            )
            if (folder / f).exists()
        ]
        items.append(
            {
                "name": folder.name,
                "created_at": (manifest or {}).get("created_at"),
                "reason": (manifest or {}).get("reason"),
                "schema_version": ((manifest or {}).get("database") or {}).get("schema_version"),
                "size_bytes": size,
                "components": components,
                "has_checksums": (folder / "SHA256SUMS").exists(),
                "manifest_ok": manifest is not None,
            }
        )
    return items


def verify_backup(root: Path | None, name: str) -> dict[str, Any]:
    """Comprueba las sumas SHA-256 de una copia (lo mismo que verify_backup.ps1, paso 1)."""
    if root is None or not re.fullmatch(r"nexaro-[A-Za-z0-9_-]{1,80}", name):
        raise Rejected("bad_backup")
    folder = (root / name).resolve()
    if folder.parent != root.resolve() or not folder.is_dir():
        raise Rejected("backup_not_found")
    sums = folder / "SHA256SUMS"
    if not sums.exists():
        return {"name": name, "ok": False, "error": "sin SHA256SUMS"}
    problems, checked = [], 0
    for line in sums.read_text(encoding="utf-8-sig").splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2:
            continue
        expected, rel = parts[0].lower(), parts[1].lstrip("*").replace("\\", "/")
        target = (folder / rel).resolve()
        if folder not in target.parents:
            problems.append(f"{rel}: ruta fuera de la copia")
            continue
        if not target.is_file():
            problems.append(f"{rel}: falta")
            continue
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        checked += 1
        if digest.hexdigest() != expected:
            problems.append(f"{rel}: suma distinta")
    return {
        "name": name,
        "ok": not problems and checked > 0,
        "checked": checked,
        "problems": problems[:20],
    }


# --- socket para el backend -----------------------------------------------------------------


class Service:
    def __init__(self, config: Config, lifecycle: Lifecycle) -> None:
        self.config = config
        self.lifecycle = lifecycle

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        if request.get("v") != PROTOCOL_VERSION:
            raise Rejected("bad_version")
        op = request.get("op")
        if op == "status":
            return self.lifecycle.status()
        if op == "stats":
            return {"stats": self.lifecycle.stats()}
        if op == "logs":
            return {
                "lines": self.lifecycle.logs(
                    str(request.get("service", "")),
                    int(request.get("tail", 200)),
                    request.get("since"),
                )
            }
        if op == "journal":
            return {"journal": self.lifecycle.journal.tail(int(request.get("limit", 50)))}
        if op == "backups":
            root = self.config.backups_dir
            return {"backups": list_backups(root), "root": str(root) if root else None}
        if op == "verify_backup":
            return {
                "verification": verify_backup(self.config.backups_dir, str(request.get("name", "")))
            }
        if op == "action":
            actor = str(request.get("actor", "?"))[:200]
            # El resultado va en su propio campo: su `ok` (¿salió bien la acción?) no debe pisar
            # el `ok` del protocolo (¿se atendió la petición?).
            outcome = self.lifecycle.act(
                str(request.get("action")), request.get("service") or None, actor, "control-center"
            )
            return {"outcome": outcome}
        raise Rejected("bad_op")

    def serve_connection(self, conn: socket.socket) -> None:
        conn.settimeout(10.0)
        try:
            creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEERCRED.size)
            _pid, uid, _gid = _PEERCRED.unpack(creds)
            if uid != self.config.peer_uid:
                log.warning("conexión rechazada: uid %s", uid)
                send_message(conn, {"ok": False, "error": "forbidden"}, MAX_RESPONSE_BYTES)
                return
            request = recv_message(conn, MAX_REQUEST_BYTES)
            conn.settimeout(None)
            try:
                response = {"ok": True, **self.handle(request)}
            except Rejected as exc:
                response = {"ok": False, "error": exc.code}
            except (TypeError, ValueError):
                response = {"ok": False, "error": "bad_request"}
            conn.settimeout(30.0)
            send_message(conn, response, MAX_RESPONSE_BYTES)
        except (ExecutorError, OSError, ValueError) as exc:
            log.warning("conexión fallida: %s", type(exc).__name__)

    def serve_forever(self, server: socket.socket) -> None:
        while True:
            conn, _ = server.accept()
            threading.Thread(target=self._serve_and_close, args=(conn,), daemon=True).start()

    def _serve_and_close(self, conn: socket.socket) -> None:
        with conn:
            self.serve_connection(conn)


def bind(path: Path) -> socket.socket:
    if path.is_socket() or path.is_symlink():
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o117)  # 0660: el grupo del backend (10001) conecta; nadie más
    try:
        server.bind(str(path))
    finally:
        os.umask(old)
    server.listen(16)
    return server


# --- página de recuperación -----------------------------------------------------------------


def load_token(state_dir: Path) -> str:
    path = state_dir / "token"
    if path.exists():
        return path.read_text(encoding="ascii").strip()
    token = secrets.token_urlsafe(24)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(token)
    return token


PAGE = (
    '<!doctype html><html lang="es"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    "<title>NEXARO: recuperación</title><style>"
    "body{{font:15px/1.5 system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem;"
    "color:#1d1d1b;background:#f6f5f1}}h1{{font-size:1.3rem}}"
    "table{{width:100%;border-collapse:collapse}}"
    "td,th{{text-align:left;padding:.4rem;border-bottom:1px solid #ddd}}"
    ".ok{{color:#2f6b1f}}.bad{{color:#a12a2a}}input,button{{font:inherit;padding:.5rem .7rem}}"
    "button{{background:#c5e866;border:0;border-radius:6px;font-weight:600;cursor:pointer}}"
    ".msg{{padding:.6rem;border-radius:6px;background:#fff}}</style></head><body>"
    "<h1>NEXARO: recuperación</h1><p>Página del <code>controller</code>. Funciona aunque el "
    "backend esté parado. Solo permite ver el estado y <strong>arrancar</strong> la "
    "plataforma.</p>{message}"
    "<table><tr><th>Servicio</th><th>Estado</th><th>Salud</th></tr>{rows}</table>"
    '<form method="post" action="/startup"><p><label>Token '
    "(<code>docker exec nexaro-controller cat /state/token</code>)<br>"
    '<input name="token" type="password" autocomplete="off" required></label></p>'
    '<button type="submit">Arrancar NEXARO</button></form></body></html>'
)


def recovery_handler(
    lifecycle: Lifecycle, token: str, config: Config
) -> type[BaseHTTPRequestHandler]:
    attempts: list[float] = []
    lock = threading.Lock()
    # Defensa frente a DNS rebinding: una web externa que resuelva su dominio a 127.0.0.1 llegaría
    # con su propio Host. Solo se atienden los Host locales (los de los orígenes permitidos y el
    # puerto interno, que usa el healthcheck).
    hosts = {o.split("://", 1)[-1] for o in config.allowed_origins} | {
        f"127.0.0.1:{config.port}",
        f"localhost:{config.port}",
    }

    class Handler(BaseHTTPRequestHandler):
        server_version = "nexaro-controller"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:  # sin IP ni ruta completa en logs
            log.info("recuperación %s %s", self.command, self.path.split("?")[0])

        def _send(
            self, status: int, body: str, content_type: str = "text/html; charset=utf-8"
        ) -> None:
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                "frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def _page(self, message: str = "") -> str:
            rows = "".join(
                f"<tr><td>{html.escape(s['name'])}</td>"
                f"<td class='{'ok' if s.get('state') == 'running' else 'bad'}'>"
                f"{html.escape(str(s.get('state')))}</td>"
                f"<td>{html.escape(str(s.get('health') or '—'))}</td></tr>"
                for s in lifecycle.status()["services"]
            )
            return PAGE.format(
                rows=rows, message=f"<p class='msg'>{message}</p>" if message else ""
            )

        def _host_ok(self) -> bool:
            if self.headers.get("Host") in hosts:
                return True
            self._send(421, "Host no permitido", "text/plain; charset=utf-8")
            return False

        def do_GET(self) -> None:
            if not self._host_ok():
                return
            if self.path.split("?")[0] == "/status.json":
                self._send(200, json.dumps(lifecycle.status()), "application/json")
            elif self.path.split("?")[0] == "/":
                self._send(200, self._page())
            else:
                self._send(404, "No encontrado", "text/plain; charset=utf-8")

        def do_POST(self) -> None:
            if not self._host_ok():
                return
            if self.path != "/startup":
                self._send(404, "No encontrado", "text/plain; charset=utf-8")
                return
            origin = self.headers.get("Origin")
            if origin not in config.allowed_origins:
                self._send(403, "Origen no permitido", "text/plain; charset=utf-8")
                return
            with lock:
                now = time.monotonic()
                attempts[:] = [t for t in attempts if now - t < 60]
                if len(attempts) >= 5:
                    self._send(429, self._page("Demasiados intentos. Espera un minuto."))
                    return
                attempts.append(now)
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            form = parse_qs(self.rfile.read(length).decode(errors="replace"))
            given = (form.get("token") or [""])[0]
            if not hmac.compare_digest(given.encode(), token.encode()):
                lifecycle.journal.write({"event": "recovery_denied"})
                self._send(403, self._page("Token incorrecto."))
                return
            try:
                outcome = lifecycle.act("startup", None, "página de recuperación", "recovery")
            except Rejected as exc:
                self._send(409, self._page(f"No se pudo: {html.escape(exc.code)}."))
                return
            text = (
                "Plataforma arrancada."
                if outcome["ok"]
                else "Arranque incompleto: "
                + html.escape(
                    ", ".join(
                        f"{r['name']}: {r.get('error')}" for r in outcome["results"] if not r["ok"]
                    )
                )
            )
            self._send(200, self._page(text))

    return Handler


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )
    config = Config.from_env()
    config.state_dir.mkdir(parents=True, exist_ok=True)
    journal = Journal(config.state_dir / "journal.jsonl")
    lifecycle = Lifecycle(config, DockerClient(), journal)
    token = load_token(config.state_dir)
    log.info("servicios permitidos (orden de arranque): %s", ", ".join(config.services))
    # 0.0.0.0 dentro del contenedor; compose solo lo publica en 127.0.0.1 del equipo.
    bind_all = "0.0.0.0"  # noqa: S104  # nosec B104 - el host solo publica 127.0.0.1
    http_server = ThreadingHTTPServer(
        (bind_all, config.port), recovery_handler(lifecycle, token, config)
    )
    threading.Thread(target=http_server.serve_forever, daemon=True, name="recovery").start()
    service = Service(config, lifecycle)
    with bind(config.socket_path) as server:
        service.serve_forever(server)
    return 0


if __name__ == "__main__":
    sys.exit(main())
