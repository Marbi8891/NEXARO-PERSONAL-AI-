"""Agente de red privada (scripts/remote_access.ps1, ADR-0053): se ejecuta el script real con un
`tailscale` y un `docker` simulados, sin red ni Tailscale de verdad. Necesita PowerShell 7 (en la
CI está; en un equipo sin `pwsh` estas pruebas se omiten). Las comprobaciones estáticas corren
siempre."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "remote_access.ps1"
PWSH = shutil.which("pwsh")
needs_pwsh = pytest.mark.skipif(PWSH is None, reason="sin PowerShell 7")

DNS = "thinkpad.tail1234.ts.net"
SELF = {
    "HostName": "thinkpad",
    "DNSName": f"{DNS}.",
    "TailscaleIPs": ["100.64.0.1", "fd7a:115c:a1e0::1"],
    "OS": "windows",
    "Online": True,
    "LastSeen": "0001-01-01T00:00:00Z",
    "PublicKey": "nodekey:secreto-no-debe-salir",
    "UserID": 1234,
}
PHONE = {
    "HostName": "pixel",
    "DNSName": "pixel.tail1234.ts.net.",
    "TailscaleIPs": ["100.64.0.2"],
    "OS": "android",
    "Online": False,
    "LastSeen": "2026-12-07T20:15:00Z",
    "PublicKey": "nodekey:otro",
    "Tags": None,
}


def running_status() -> dict[str, object]:
    return {
        "Version": "1.90.0-t",
        "BackendState": "Running",
        "MagicDNSSuffix": "tail1234.ts.net",
        "CertDomains": [DNS],
        "Health": [],
        "Self": SELF,
        "Peer": {"nodekey:abc": PHONE},
        "User": {"1234": {"LoginName": "persona@example.com"}},
    }


def serve_to(port: int, funnel: bool = False) -> dict[str, object]:
    config: dict[str, object] = {
        "TCP": {"443": {"HTTPS": True}},
        "Web": {f"{DNS}:443": {"Handlers": {"/": {"Proxy": f"http://127.0.0.1:{port}"}}}},
    }
    if funnel:
        config["AllowFunnel"] = {f"{DNS}:443": True}
    return config


TAILSCALE_SHIM = """#!/bin/sh
echo "$@" >> "$TS_LOG"
case "$*" in
  "status --json") f="$TS_DIR/status.json"; [ -f "$f" ] && cat "$f" && exit 0; exit 1 ;;
  "serve status --json") f="$TS_DIR/serve.json"; [ -f "$f" ] && cat "$f" && exit 0; exit 1 ;;
  "serve --bg --https=443 http://127.0.0.1:"*) exit 0 ;;
  "serve --https=443 off") exit 0 ;;
esac
echo "inesperado: $*" >&2
exit 2
"""

DOCKER_SHIM = """#!/bin/sh
f="$DOCKER_DIR/$2.ports"
if [ "$1" = "port" ] && [ -f "$f" ]; then
  if [ -n "$3" ]; then sed -n 's/.*-> //p' "$f"; else cat "$f"; fi
  exit 0
fi
if [ "$1" = "inspect" ] && [ -f "$DOCKER_DIR/$4.env" ]; then cat "$DOCKER_DIR/$4.env"; exit 0; fi
exit 1
"""


@pytest.fixture
def health_server() -> Iterator[int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            ok = self.path == "/api/health/live"
            body = b'{"status":"ok"}' if ok else b"{}"
            self.send_response(200 if ok else 404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield int(server.server_address[1])
    server.shutdown()


class Agent:
    def __init__(self, base: Path) -> None:
        self.repo = base / "repo"
        (self.repo / "scripts").mkdir(parents=True)
        shutil.copy(SCRIPT, self.repo / "scripts" / "remote_access.ps1")
        self.bin = base / "bin"
        self.bin.mkdir()
        self.ts_dir = base / "ts"
        self.ts_dir.mkdir()
        self.docker_dir = base / "docker"
        self.docker_dir.mkdir()
        self.out = base / "out"
        self.ts_log = base / "ts.log"
        self.ts_log.touch()
        self._shim("docker", DOCKER_SHIM)

    def _shim(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)

    def install_tailscale(self, status: object | str | None, serve: object | None = None) -> None:
        self._shim("tailscale", TAILSCALE_SHIM)
        if status is not None:
            text = status if isinstance(status, str) else json.dumps(status)
            (self.ts_dir / "status.json").write_text(text, encoding="utf-8")
        if serve is not None:
            (self.ts_dir / "serve.json").write_text(json.dumps(serve), encoding="utf-8")

    def publish(self, container: str, host_port: str) -> None:
        (self.docker_dir / f"{container}.ports").write_text(
            f"8000/tcp -> {host_port}\n", encoding="utf-8"
        )

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "HOME": str(self.repo.parent),
            "TS_LOG": str(self.ts_log),
            "TS_DIR": str(self.ts_dir),
            "DOCKER_DIR": str(self.docker_dir),
        }
        command = [
            str(PWSH),
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(self.repo / "scripts" / "remote_access.ps1"),
            *args,
            "-OutDir",
            str(self.out),
        ]
        return subprocess.run(  # noqa: S603
            command, capture_output=True, text=True, encoding="utf-8", env=env, check=False
        )

    def snapshot(self) -> dict[str, object]:
        proc = self.run("snapshot")
        assert proc.returncode == 0, proc.stdout + proc.stderr
        data: dict[str, object] = json.loads((self.out / "status.json").read_text("utf-8"))
        return data

    def operations(self) -> list[dict[str, object]]:
        path = self.out / "operations.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]

    def ts_calls(self) -> list[str]:
        return self.ts_log.read_text("utf-8").splitlines()


@pytest.fixture
def agent(tmp_path: Path) -> Agent:
    return Agent(tmp_path)


# --- Comprobaciones estáticas (siempre) -------------------------------------------------------


def test_agent_never_builds_shell_command_lines() -> None:
    text = SCRIPT.read_text(encoding="utf-8-sig")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    for forbidden in ("Invoke-Expression", "iex ", "cmd /c", "cmd.exe", "Start-Process"):
        assert forbidden not in code, forbidden
    assert not re.search(r"&\s*\$ts\s+funnel", code)  # nunca ejecuta funnel
    # Los nombres de contenedor que llegan a docker están validados.
    assert "[ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$')][string]$Backend" in code
    assert "if (-not $Apply)" in code


def test_agent_snapshot_is_written_atomically_and_without_identities() -> None:
    text = SCRIPT.read_text(encoding="utf-8-sig")
    assert "Move-Item -LiteralPath $tmp -Destination (Join-Path $dir 'status.json') -Force" in text
    for field in ("PublicKey", "LoginName", "UserID"):
        assert (
            field
            not in text.split("function ConvertTo-Device", 1)[1].split("function Test-Http")[0]
        )


# --- Ejecución real del script ----------------------------------------------------------------


@needs_pwsh
def test_snapshot_without_tailscale_installed(agent: Agent, health_server: int) -> None:
    agent.publish("nexaro-backend", f"127.0.0.1:{health_server}")
    data = agent.snapshot()
    assert data["schema"] == 1
    ts = data["tailscale"]
    assert isinstance(ts, dict) and ts["installed"] is False and ts["backend_state"] is None
    nexaro = data["nexaro"]
    assert isinstance(nexaro, dict)
    assert nexaro["port"] == health_server and nexaro["port_source"] == "docker"
    assert nexaro["backend_loopback_only"] is True and nexaro["health"]["ok"] is True


@needs_pwsh
def test_snapshot_with_the_service_stopped_does_not_query_serve(agent: Agent) -> None:
    agent.install_tailscale({**running_status(), "BackendState": "Stopped"}, serve_to(8002))
    data = agent.snapshot()
    assert data["tailscale"]["backend_state"] == "Stopped"  # type: ignore[index]
    assert data["serve"]["available"] is False  # type: ignore[index]
    assert not any(call.startswith("serve") for call in agent.ts_calls())


@needs_pwsh
def test_snapshot_with_serve_active_keeps_only_safe_fields(
    agent: Agent, health_server: int
) -> None:
    agent.publish("nexaro-backend", f"127.0.0.1:{health_server}")
    agent.install_tailscale(running_status(), serve_to(health_server))
    data = agent.snapshot()
    raw = (agent.out / "status.json").read_text("utf-8")
    assert "nodekey" not in raw and "persona@example.com" not in raw
    ts = data["tailscale"]
    assert isinstance(ts, dict)
    assert ts["self"]["dns_name"] == DNS and ts["self"]["last_seen"] is None
    assert ts["peers"] == [
        {
            "name": "pixel",
            "dns_name": "pixel.tail1234.ts.net",
            "ips": ["100.64.0.2"],
            "os": "android",
            "online": False,
            "last_seen": "2026-12-07T20:15:00Z",
            "is_self": False,
            "exit_node": False,
            "tags": [],
        }
    ]
    serve = data["serve"]
    assert serve == {  # type: ignore[comparison-overlap]
        "available": True,
        "targets": [
            {"host": f"{DNS}:443", "path": "/", "proxy": f"http://127.0.0.1:{health_server}"}
        ],
        "funnel_hosts": [],
    }
    checks = data["checks"]
    assert isinstance(checks, dict)
    assert checks["dns"]["name"] == DNS  # no resuelve fuera de la tailnet: se informa, no falla
    assert checks["https"]["url"] == f"https://{DNS}/api/health/live"


@needs_pwsh
def test_snapshot_detects_funnel(agent: Agent) -> None:
    agent.install_tailscale(running_status(), serve_to(8002, funnel=True))
    data = agent.snapshot()
    assert data["serve"]["funnel_hosts"] == [f"{DNS}:443"]  # type: ignore[index]


@needs_pwsh
def test_snapshot_with_backend_down_and_ollama_published(agent: Agent) -> None:
    (agent.repo / ".env").write_text("NEXARO_PORT=8002\n", encoding="utf-8")
    agent.publish("ollama", "0.0.0.0:11434")
    data = agent.snapshot()
    nexaro = data["nexaro"]
    assert isinstance(nexaro, dict)
    assert nexaro["port"] == 8002 and nexaro["port_source"] == ".env"
    assert nexaro["backend_ports"] == [] and nexaro["backend_loopback_only"] is False
    assert nexaro["health"]["ok"] is False and nexaro["health"]["error"]
    ollama = {o["name"]: o for o in data["ollama"]}  # type: ignore[union-attr]
    assert ollama["ollama"]["published"] is True and ollama["nexaro-ollama"]["published"] is False


@needs_pwsh
def test_malformed_tailscale_output_is_reported_not_fatal(agent: Agent) -> None:
    agent.install_tailscale("esto no es json {")
    data = agent.snapshot()
    ts = data["tailscale"]
    assert isinstance(ts, dict) and ts["installed"] is True and ts["backend_state"] is None


@needs_pwsh
def test_enable_needs_apply_and_changes_nothing_without_it(agent: Agent) -> None:
    agent.install_tailscale(running_status(), {})
    proc = agent.run("enable")
    assert proc.returncode != 0 and "-Apply" in (proc.stdout + proc.stderr)
    assert not any(call.startswith("serve --bg") for call in agent.ts_calls())


@needs_pwsh
def test_enable_refuses_with_funnel_active(agent: Agent, health_server: int) -> None:
    agent.publish("nexaro-backend", f"127.0.0.1:{health_server}")
    agent.install_tailscale(running_status(), serve_to(health_server, funnel=True))
    proc = agent.run("enable", "-Apply")
    assert proc.returncode != 0 and "Funnel" in (proc.stdout + proc.stderr)
    assert not any(call.startswith("serve --bg") for call in agent.ts_calls())
    assert agent.operations()[-1]["action"] == "enable"
    assert agent.operations()[-1]["result"] == "error"


@needs_pwsh
def test_enable_refuses_a_port_not_confirmed_by_docker(agent: Agent) -> None:
    # Sin el contenedor publicado, 8001 podría ser otro servicio: no se publica nada.
    agent.install_tailscale(running_status(), {})
    proc = agent.run("enable", "-Apply")
    assert proc.returncode != 0 and "No se pudo confirmar" in (proc.stdout + proc.stderr)
    assert not any(call.startswith("serve --bg") for call in agent.ts_calls())


@needs_pwsh
def test_enable_publishes_the_real_port_and_records_the_operation(
    agent: Agent, health_server: int
) -> None:
    agent.publish("nexaro-backend", f"127.0.0.1:{health_server}")
    agent.install_tailscale(running_status(), {})
    proc = agent.run("enable", "-Apply")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"serve --bg --https=443 http://127.0.0.1:{health_server}" in agent.ts_calls()
    last = agent.operations()[-1]
    assert last["action"] == "enable" and last["result"] == "ok"
    assert (agent.out / "status.json").exists()  # el panel se actualiza al momento
    assert "Falta en el backend" in proc.stdout  # el backend aún no admite la URL privada


@needs_pwsh
def test_enable_does_not_nag_when_the_backend_already_accepts_the_url(
    agent: Agent, health_server: int
) -> None:
    agent.publish("nexaro-backend", f"127.0.0.1:{health_server}")
    env = [f"ALLOWED_ORIGINS=https://{DNS},http://localhost:8002", "COOKIE_SECURE=true"]
    (agent.docker_dir / "nexaro-backend.env").write_text(json.dumps(env), encoding="utf-8")
    agent.install_tailscale(running_status(), {})
    proc = agent.run("enable", "-Apply")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Falta en el backend" not in proc.stdout


@needs_pwsh
def test_disable_records_the_operation(agent: Agent) -> None:
    agent.install_tailscale(running_status(), serve_to(8002))
    proc = agent.run("disable", "-Apply")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "serve --https=443 off" in agent.ts_calls()
    assert agent.operations()[-1]["action"] == "disable"


@needs_pwsh
@pytest.mark.parametrize("bad", ["nexaro;rm -rf /", "$(whoami)", "a b", "../x"])
def test_malformed_parameters_are_rejected_before_running_anything(agent: Agent, bad: str) -> None:
    agent.install_tailscale(running_status(), {})
    proc = agent.run("snapshot", "-Backend", bad)
    assert proc.returncode != 0
    assert agent.ts_calls() == [] and not (agent.out / "status.json").exists()
