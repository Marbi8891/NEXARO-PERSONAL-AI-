"""El endurecimiento del contenedor es parte del repositorio: estos tests evitan que se pierda."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
# Bloque del servicio backend (el de Ollama incluido se prueba en test_compose_stack.py).
BACKEND = COMPOSE.split("\n  backend:\n", 1)[1].split("\n  executor:\n", 1)[0]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")


def test_backend_runs_with_minimal_privileges() -> None:
    for required in ("read_only: true", "no-new-privileges:true", "- ALL", "pids_limit:"):
        assert required in COMPOSE, required
    assert re.search(r"^\s+mem_limit:\s*\S+", COMPOSE, re.MULTILINE)
    assert re.search(r"^\s+cpus:\s*[\d.]+", COMPOSE, re.MULTILINE)
    assert "privileged" not in COMPOSE
    # El único network_mode admitido es `none` (servicio executor, ADR-0051): nunca `host`.
    assert set(re.findall(r"network_mode:\s*(\S+)", COMPOSE)) <= {"none"}
    assert "network_mode" not in BACKEND
    # El socket de Docker solo lo monta el controller (perfil `control`, ADR-0052).
    assert "docker.sock" not in BACKEND
    assert COMPOSE.count("/var/run/docker.sock:/var/run/docker.sock") == 1


def test_only_localhost_port_and_no_secrets_in_compose() -> None:
    # El puerto del host puede venir de NEXARO_PORT, pero la IP es SIEMPRE 127.0.0.1 literal.
    ports = re.findall(r'^\s+- "([^"]+:\d+)"$', COMPOSE, re.MULTILINE)
    ports = [p for p in ports if p.count(":") >= 2]
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    assert "127.0.0.1:${NEXARO_PORT:-8001}:8000" in ports
    assert not re.search(r"(PASSWORD|SECRET|TOKEN|API_KEY)\s*:\s*\"?[^\s\"$]", COMPOSE)


def test_logs_are_rotated() -> None:
    assert "max-size:" in COMPOSE and "max-file:" in COMPOSE


def test_image_is_pinned_by_digest_and_runs_as_non_root() -> None:
    assert re.search(r"^FROM python:[\w.\-]+@sha256:[0-9a-f]{64}$", DOCKERFILE, re.MULTILINE)
    assert "USER 10001:10001" in DOCKERFILE
    assert "HEALTHCHECK" in DOCKERFILE


def test_data_volume_is_the_only_writable_mount() -> None:
    mounts = re.findall(r"^\s+- (\S+:/\S+)$", BACKEND, re.MULTILINE)
    assert any(m.startswith("nexaro_data:/data") for m in mounts)
    # Además de /data, solo los volúmenes compartidos con el ejecutor (ADR-0051).
    shared = (
        "nexaro_data:",
        "nexaro_workspaces:/workspaces",
        "nexaro_executor:/run/nexaro-executor",
        "nexaro_controller:/run/nexaro-controller",
    )
    others = [m for m in mounts if not m.startswith(shared)]
    assert all(m.endswith(":ro") for m in others), others  # p. ej. ./frontend:/app/frontend:ro
