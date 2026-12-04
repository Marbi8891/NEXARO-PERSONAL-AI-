"""compose.sandbox.yaml: topología de seguridad del sandbox opcional."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SANDBOX = (ROOT / "compose.sandbox.yaml").read_text(encoding="utf-8")
BASE = (ROOT / "compose.yaml").read_text(encoding="utf-8")
DOCKER = shutil.which("docker")
TOKEN = "k" * 40


def merged(token: str | None = TOKEN) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "NEXARO_RUNNER_TOKEN"}
    if token is not None:
        env["NEXARO_RUNNER_TOKEN"] = token
    # Ejecuta exclusivamente el subcomando fijo de Compose; sin shell ni entrada de usuario.  # noqa: S603  # nosec B603
    return subprocess.run(
        [DOCKER or "docker", "compose", "-f", "compose.yaml", "-f", "compose.sandbox.yaml",
         "config", "--format", "json"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=False,
    )


def config() -> dict[str, Any]:
    proc = merged()
    if proc.returncode != 0 and "docker compose" in proc.stderr.lower():
        pytest.skip("sin docker compose")
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_default_stack_never_sees_the_docker_socket() -> None:
    assert "docker.sock" not in BASE
    assert not re.search(r"^  (runner|docker-broker):$", BASE, re.MULTILINE)
    assert "NEXARO_CODE_RUNNER_URL" not in BASE
    assert "NEXARO_RUNNER_TOKEN" not in BASE


def test_only_the_broker_mounts_the_socket_read_only() -> None:
    assert SANDBOX.count("docker.sock") == 1
    assert "- /var/run/docker.sock:/var/run/docker.sock:ro" in SANDBOX


def test_broker_is_a_policy_enforcing_service() -> None:
    broker = SANDBOX.split("\n  docker-broker:\n", 1)[1].split("\nnetworks:\n", 1)[0]
    assert "nexaro_runner.docker_broker:create_app" in broker
    assert "CONTAINERS:" not in broker
    assert "NEXARO_RUNNER_TOKEN" in broker
    assert 'user: "0:0"' in broker
    assert "cap_drop:" in broker
    assert "no-new-privileges:true" in broker


def test_runner_authenticates_to_the_broker() -> None:
    runner = SANDBOX.split("\n  runner:\n", 1)[1].split("\n  docker-broker:\n", 1)[0]
    assert 'NEXARO_RUNNER_DOCKER_HOST: "tcp://docker-broker:2375"' in runner
    assert "NEXARO_RUNNER_TOKEN" in runner


def test_token_is_mandatory_and_never_literal() -> None:
    assert SANDBOX.count("${NEXARO_RUNNER_TOKEN:?") == 3
    if DOCKER:
        proc = merged(token=None)
        assert proc.returncode != 0 and "NEXARO_RUNNER_TOKEN" in proc.stderr


@pytest.mark.skipif(DOCKER is None, reason="sin CLI de Docker")
def test_merged_stack_isolates_runner_and_broker() -> None:
    services = config()["services"]
    networks = config()["networks"]
    assert {"backend", "runner", "docker-broker"} <= set(services)
    for name in ("runner", "docker-broker"):
        assert not services[name].get("ports"), name
        assert services[name]["cap_drop"] == ["ALL"], name
        assert "no-new-privileges:true" in services[name]["security_opt"], name
        assert not services[name].get("privileged"), name
    sockets = {
        name: [v["source"] for v in service.get("volumes", [])
               if "docker.sock" in v.get("source", "")]
        for name, service in services.items()
    }
    assert sockets == {
        "backend": [], "runner": [], "docker-broker": ["/var/run/docker.sock"]
    }
    assert set(services["runner"]["networks"]) == {"runner_net", "docker_api"}
    assert set(services["docker-broker"]["networks"]) == {"docker_api"}
    assert services["docker-broker"]["user"] == "0:0"
    assert services["docker-broker"]["read_only"] is True
    assert "docker_api" not in services["backend"]["networks"]
    assert networks["runner_net"]["internal"] is True
    assert networks["docker_api"]["internal"] is True
    assert services["runner"]["read_only"] is True
    assert services["runner"]["environment"]["NEXARO_CODE_SANDBOX_NETWORK_DISABLED"] == "true"
    assert services["backend"]["environment"]["NEXARO_CODE_RUNNER_URL"] == "http://runner:8100"
