"""Servidores MCP en contenedores (Enterprise M6b, ADR-EAP-005), con el puente real
(`infrastructure/mcp/bridge.py`) y un servidor MCP falso por stdio: configuración sin SSRF,
descubrimiento, clasificación humana, reclasificación al cambiar el esquema, activación y
concesión explícitas, y ejecución de extremo a extremo por el bucle de M4."""

import asyncio
import json
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from nexaro_api import agent_registry, agent_tools
from nexaro_api.bootstrap import migrate
from nexaro_core.config import Settings
from nexaro_core.database import Database, begin_write
from nexaro_core.identity import create_user
from products.agent_runtime import engine, mcp, registry, tools
from products.agent_runtime.contracts import ExecutionLimits
from products.agent_runtime.runner import Runner
from tests.conftest import HEADERS, ORIGIN, PASSWORD

ROOT = Path(__file__).resolve().parents[2]
ECHO = {
    "name": "echo",
    "description": "Devuelve el texto",
    "inputSchema": {
        "type": "object",
        "properties": {"text": {"type": "string", "maxLength": 100}},
        "required": ["text"],
        "$schema": "http://json-schema.org/draft-07/schema#",
    },
}
FAIL = {"name": "fail", "inputSchema": {"type": "object"}}
WEIRD = {
    "name": "weird",
    "inputSchema": {"type": "object", "properties": {"q": {"type": "string", "pattern": "^a"}}},
}
READ = {
    "category": "read",
    "risk": 1,
    "side_effects": False,
    "idempotent": True,
    "required_permission": "agents:run",
    "timeout_seconds": 5,
}
Factory = Callable[..., TestClient]


@pytest.fixture
def mcp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Raíz de sockets, puente en marcha y catálogo editable del servidor falso."""
    # Ruta corta: un socket Unix admite 108 bytes, y tmp_path puede pasarse.
    root = Path("/tmp") / f"mcp-{uuid.uuid4().hex[:8]}"  # noqa: S108
    (root / "demo").mkdir(parents=True)
    catalog = root / "catalog.json"
    catalog.write_text(json.dumps({"tools": [ECHO, FAIL, WEIRD]}), encoding="utf-8")
    sock = root / "demo" / "server.sock"
    bridge = subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            str(ROOT / "infrastructure/mcp/bridge.py"),
            str(sock),
            "--",
            sys.executable,
            str(ROOT / "tests/fixtures/fake_mcp_server.py"),
            str(catalog),
        ]
    )
    for _ in range(100):
        if sock.exists():
            break
        time.sleep(0.05)
    monkeypatch.setattr(mcp, "SOCKET_ROOT", root)
    yield root
    bridge.kill()
    bridge.wait()
    for path in sorted(root.rglob("*"), reverse=True):
        path.unlink() if not path.is_dir() else path.rmdir()
    root.rmdir()


@pytest.fixture
def servers(mcp_root: Path) -> dict[str, Path]:
    return mcp.parse_servers(f"demo={mcp_root / 'demo' / 'server.sock'}")


@pytest.fixture
def store(tmp_path: Path) -> Database:
    db = Database(tmp_path / "mcp.db")
    db.ensure_parent()
    migrate(db)
    return db


@pytest.mark.parametrize(
    "value",
    [
        "x=http://evil.example/mcp",
        "x=localhost:8080",
        "x=relative/server.sock",
        "x=/run/mcp/../etc/server.sock",
        "x=/tmp/server.sock",
        "x=/run/mcp/x/server.txt",
        "X=/run/mcp/x/server.sock",
        "x=/run/mcp/a.sock,x=/run/mcp/b.sock",
        "sin-igual",
    ],
)
def test_config_only_accepts_local_sockets(value: str) -> None:
    with pytest.raises(mcp.McpConfigError):
        mcp.parse_servers(value, root=Path("/run/mcp"))


def test_invalid_config_stops_the_app(tmp_path: Path) -> None:
    from nexaro_api.main import create_app

    bad = Settings(database_path=tmp_path / "n.db", MCP_SERVERS="x=http://evil/")
    with pytest.raises(mcp.McpConfigError):
        create_app(bad)


def test_discover_classify_and_reclassify_on_schema_change(
    store: Database, servers: dict[str, Path], mcp_root: Path
) -> None:
    client = mcp.McpClient(servers["demo"])
    with store.connect() as db:
        begin_write(db)
        assert mcp.discover(db, "demo", client.list_tools()) == {
            "new": 2,
            "changed": 0,
            "unsupported": 1,
        }
        assert mcp.discover(db, "demo", client.list_tools()) == {
            "new": 0,
            "changed": 0,
            "unsupported": 0,
        }
        listed = {t["name"]: t for t in mcp.list_tools(db)}
        assert listed["mcp.demo.weird"]["status"] == "unsupported"
        assert "pattern" in listed["mcp.demo.weird"]["unsupported_reason"]
        with pytest.raises(tools.ToolError):
            mcp.classify(db, "mcp.demo.weird", READ, "u")
        # Las reglas del contrato se aplican: lo que escribe tiene efectos.
        with pytest.raises(tools.ToolError, match="efectos"):
            mcp.classify(db, "mcp.demo.echo", {**READ, "category": "write"}, "u")
        with pytest.raises(tools.ToolNotFoundError):  # sin clasificar no existe
            tools.get_contract(db, "mcp.demo.echo")
        mcp.classify(db, "mcp.demo.echo", READ, None)  # type: ignore[arg-type]
        assert tools.get_contract(db, "mcp.demo.echo").output_schema == mcp.OUTPUT_SCHEMA

    changed = {
        **ECHO,
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
    }
    (mcp_root / "catalog.json").write_text(json.dumps({"tools": [changed, FAIL, WEIRD]}))
    with store.connect() as db:
        begin_write(db)
        assert mcp.discover(db, "demo", client.list_tools())["changed"] == 1
        echo = next(t for t in mcp.list_tools(db) if t["name"] == "mcp.demo.echo")
        assert (echo["status"], echo["contract"], echo["version"]) == ("unclassified", None, 2)
        with pytest.raises(tools.ToolNotFoundError):
            tools.get_contract(db, "mcp.demo.echo")


def _org_with_agent(db: Any, registry_tools: list[str]) -> tuple[str, str, str]:
    user = create_user(db, f"{uuid.uuid4().hex[:8]}@example.com", PASSWORD, approved=True)
    org = str(uuid.uuid4())
    db.execute("INSERT INTO organizations (id, name, slug) VALUES (?, 'Acme', ?)", (org, org))
    db.execute(
        "INSERT INTO memberships (id, organization_id, user_id, role_id)"
        " VALUES (?, ?, ?, 'member')",
        (str(uuid.uuid4()), org, user),
    )
    agent = agent_registry.create(
        db,
        org,
        user,
        {"name": "Con MCP", "base_agent": "general", "registry_tools": registry_tools},
    )
    return org, user, agent["id"]


def _run(
    store: Database,
    servers: dict[str, Path],
    tool: str,
    *,
    enable: bool,
    grant: bool,
    args: dict[str, Any] | None = None,
    call_servers: dict[str, Path] | None = None,
) -> tuple[str, str | None, list[Any]]:
    with store.connect() as db:
        begin_write(db)
        mcp.discover(db, "demo", mcp.McpClient(servers["demo"]).list_tools())
        for name in ("mcp.demo.echo", "mcp.demo.fail"):
            mcp.classify(db, name, READ, None)  # type: ignore[arg-type]
        org, user, agent_id = _org_with_agent(db, [tool] if grant else [])
        if enable:
            tools.set_enabled(db, org, tool, True, user)
        agent = agent_registry.store.get_agent(db, org, agent_id)
        run, _ = engine.create_run(
            db,
            organization_id=org,
            goal="Probar MCP",
            limits=ExecutionLimits(),
            autonomy_level=2,
            triggered_by=user,
            agent_id=agent_id,
            agent_version=agent["version"],
            steps=[tools.step_spec(tool, args if args is not None else {"text": "hola"}, db)],
        )
    handlers = agent_tools.handlers(store, call_servers or servers)
    runner = Runner(store, handlers, lease_seconds=30)
    for _ in range(3):
        asyncio.run(runner.tick())
    with store.connect() as db:
        final = engine.get_run(db, org, run["id"])
        results = [
            m["payload"] for m in engine.list_messages(db, org, run["id"]) if m["kind"] == "result"
        ]
    return final["status"], final["error_kind"], results


def test_classified_enabled_and_granted_tool_runs_end_to_end(
    store: Database, servers: dict[str, Path]
) -> None:
    assert _run(store, servers, "mcp.demo.echo", enable=True, grant=True) == (
        "completed",
        None,
        [{"text": "eco: hola", "is_error": False}],
    )


def test_mcp_tools_start_disabled_and_need_an_explicit_grant(
    store: Database, servers: dict[str, Path]
) -> None:
    assert _run(store, servers, "mcp.demo.echo", enable=False, grant=True)[:2] == (
        "failed",
        "tool_disabled",
    )
    assert _run(store, servers, "mcp.demo.echo", enable=True, grant=False)[:2] == (
        "failed",
        "agent_without_tool",
    )


def test_tool_error_and_unavailable_server(store: Database, servers: dict[str, Path]) -> None:
    assert _run(store, servers, "mcp.demo.fail", enable=True, grant=True, args={})[:2] == (
        "failed",
        "mcp_tool_error",
    )
    gone = {"demo": servers["demo"].with_name("missing.sock")}
    result = _run(store, servers, "mcp.demo.echo", enable=True, grant=True, call_servers=gone)
    assert result[:2] == (
        "failed",
        "mcp_unavailable",
    )


def test_registry_tools_rules() -> None:
    write = tools.REGISTRY.get("python.run")
    with pytest.raises(registry.RegistryValidationError, match="supervisor"):
        registry.validate_enterprise_fields(
            {"role": "supervisor", "registry_tools": ["python.run"]}, [], lambda _: write
        )
    with pytest.raises(registry.RegistryValidationError, match="sin contrato"):
        registry.validate_enterprise_fields({"registry_tools": ["mcp.demo.nada"]}, [])
    with pytest.raises(registry.RegistryValidationError, match="'tools'"):
        registry.validate_enterprise_fields({"registry_tools": ["documents.search"]}, [])
    ok = registry.validate_enterprise_fields({"registry_tools": ["python.run"]}, [])
    assert ok["registry_tools"] == ["python.run"]


@pytest.fixture
def settings(tmp_path: Path, servers: dict[str, Path]) -> Settings:
    return Settings(
        database_path=tmp_path / "nexaro.db",
        frontend_path=tmp_path / "sin-frontend",
        allowed_origins=frozenset({ORIGIN}),
        MCP_SERVERS=",".join(f"{k}={v}" for k, v in servers.items()),
    )


def test_admin_api(logged_in: Factory) -> None:
    admin = logged_in("admin@example.com", role="admin")
    user = logged_in("user@example.com")
    assert user.get("/api/admin/mcp/servers").status_code == 403
    assert user.post("/api/admin/mcp/servers/demo/discover", headers=HEADERS).status_code == 403
    assert user.get("/api/admin/mcp/tools").status_code == 403
    [server] = admin.get("/api/admin/mcp/servers").json()["servers"]
    assert (server["name"], server["reachable"]) == ("demo", True)
    assert admin.post("/api/admin/mcp/servers/otro/discover", headers=HEADERS).status_code == 404
    assert admin.post("/api/admin/mcp/servers/demo/discover").status_code == 403  # sin Origin
    found = admin.post("/api/admin/mcp/servers/demo/discover", headers=HEADERS)
    assert found.json() == {"new": 2, "changed": 0, "unsupported": 1}
    url = "/api/admin/mcp/tools/mcp.demo.echo"
    assert user.put(url, json=READ, headers=HEADERS).status_code == 403
    done = admin.put(url, json=READ, headers=HEADERS)
    assert done.status_code == 200 and done.json()["name"] == "mcp.demo.echo"
    bad = admin.put(url, json={**READ, "category": "administration"}, headers=HEADERS)
    assert bad.status_code == 422  # administración exige riesgo alto
    assert (
        admin.put("/api/admin/mcp/tools/mcp.demo.nada", json=READ, headers=HEADERS).status_code
        == 404
    )
    statuses = {t["name"]: t["status"] for t in admin.get("/api/admin/mcp/tools").json()["tools"]}
    assert statuses["mcp.demo.echo"] == "classified"
