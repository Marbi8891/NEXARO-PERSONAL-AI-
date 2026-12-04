"""Broker de API Docker de mínimo privilegio para nexaro-runner.

No es un proxy HTTP genérico: expone solo las operaciones que necesita el runner y
valida la especificación completa antes de permitir crear un contenedor.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, Response

from nexaro_runner.config import RunnerSettings, get_settings

LABEL = "nexaro.sandbox"
CONTAINER_ID = re.compile(r"^[0-9a-f]{64}$")
CONTAINER_NAME = re.compile(r"^nexaro-sbx-[0-9a-f]{12}$")
NONCE = re.compile(r"^[0-9a-f]{32}$")
MAX_BODY = 180_000
MAX_PAYLOAD = 120_000
MAX_FILES = 50
MAX_FILE_BYTES = 80_000
MAX_TOTAL_FILE_BYTES = 90_000
MAX_PATH_CHARS = 240
FIXED_CMD = ["python", "-I", "-B", "/opt/nexaro/run.py"]
FIXED_USER = "65534:65534"
FIXED_HOST_CONFIG = {
    "NetworkMode": "none",
    "ReadonlyRootfs": True,
    "Privileged": False,
    "CapDrop": ["ALL"],
    "SecurityOpt": ["no-new-privileges"],
    "MemorySwap": 512 * 1024**2,
    "NanoCpus": 1_000_000_000,
    "PidsLimit": 64,
    "IpcMode": "none",
    "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=64m,mode=1777"},  # noqa: S108  # nosec B108
    "Binds": [],
    "Mounts": [],
    "Devices": [],
    "Ulimits": [
        {"Name": "nofile", "Soft": 256, "Hard": 256},
        {"Name": "fsize", "Soft": 16 * 1024**2, "Hard": 16 * 1024**2},
        {"Name": "core", "Soft": 0, "Hard": 0},
    ],
    "LogConfig": {"Type": "json-file", "Config": {"max-size": "1m"}},
    "AutoRemove": False,
    "RestartPolicy": {"Name": "no"},
}


def _docker_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://docker",
        transport=transport or httpx.AsyncHTTPTransport(uds="/var/run/docker.sock"),
        timeout=30,
    )


def _validate_payload(encoded: str) -> None:
    if not isinstance(encoded, str) or len(encoded) > MAX_PAYLOAD:
        raise HTTPException(422, "Sandbox payload exceeds policy")
    try:
        decoded = base64.b64decode(encoded, validate=True)
        files = json.loads(decoded)
    except (ValueError, TypeError, binascii.Error):
        raise HTTPException(422, "Invalid sandbox payload") from None
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(422, "Sandbox payload must contain 1..50 files")
    seen: set[str] = set()
    total_bytes = 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "content"}:
            raise HTTPException(422, "Invalid sandbox file entry")
        path, content = item["path"], item["content"]
        if not isinstance(path, str) or not isinstance(content, str):
            raise HTTPException(422, "Sandbox paths and contents must be text")
        if not path or len(path) > MAX_PATH_CHARS or "\\" in path or "\x00" in path:
            raise HTTPException(422, "Invalid sandbox file path")
        parsed = PurePosixPath(path)
        if (
            parsed.is_absolute()
            or not parsed.parts
            or parsed.as_posix() != path
            or any(part in {"", ".", ".."} for part in parsed.parts)
        ):
            raise HTTPException(422, "Sandbox paths must be relative and normalized")
        normalized = parsed.as_posix().casefold()
        if normalized in seen:
            raise HTTPException(422, "Duplicate sandbox file path")
        seen.add(normalized)
        if "\x00" in content:
            raise HTTPException(422, "Sandbox file content contains a NUL byte")
        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError:
            raise HTTPException(422, "Sandbox file content is not valid UTF-8") from None
        if size > MAX_FILE_BYTES:
            raise HTTPException(413, "Sandbox file exceeds policy")
        total_bytes += size
        if total_bytes > MAX_TOTAL_FILE_BYTES:
            raise HTTPException(413, "Sandbox files exceed total size policy")


def _validate_create(body: Any, settings: RunnerSettings) -> None:
    if not isinstance(body, dict):
        raise HTTPException(422, "Docker create body must be an object")
    required = {
        "Image", "Cmd", "Env", "User", "WorkingDir", "NetworkDisabled",
        "AttachStdin", "OpenStdin", "Tty", "Labels", "HostConfig",
    }
    if set(body) != required:
        raise HTTPException(422, "Unexpected Docker create fields")
    if body["Image"] != settings.image or body["Cmd"] != FIXED_CMD:
        raise HTTPException(422, "Image or command not allowed")
    if body["User"] != FIXED_USER or body["WorkingDir"] != "/tmp":  # noqa: S108  # nosec B108
        raise HTTPException(422, "Container identity or working directory not allowed")
    if body["NetworkDisabled"] is not True:
        raise HTTPException(422, "Sandbox network must be disabled")
    if any(body[key] is not False for key in ("AttachStdin", "OpenStdin", "Tty")):
        raise HTTPException(422, "Interactive containers are forbidden")
    if body["Labels"] != {LABEL: "1"}:
        raise HTTPException(422, "Sandbox label required")
    host = body["HostConfig"]
    expected = dict(FIXED_HOST_CONFIG)
    expected["Memory"] = settings.memory_bytes
    expected["MemorySwap"] = settings.memory_bytes
    expected["NanoCpus"] = int(settings.cpu_limit * 1_000_000_000)
    expected["PidsLimit"] = settings.pids_limit
    if not isinstance(host, dict) or set(host) != set(expected):
        raise HTTPException(422, "Unexpected HostConfig fields")
    if host != expected:
        raise HTTPException(422, "HostConfig violates sandbox policy")
    env = body["Env"]
    if not isinstance(env, list) or len(env) != 6 or not all(isinstance(v, str) for v in env):
        raise HTTPException(422, "Invalid sandbox environment")
    values: dict[str, str] = {}
    for entry in env:
        key, sep, value = entry.partition("=")
        if not sep or key in values:
            raise HTTPException(422, "Invalid sandbox environment")
        values[key] = value
    allowed = {
        "NEXARO_SANDBOX_PAYLOAD", "NEXARO_SANDBOX_NONCE",
        "NEXARO_SANDBOX_TIMEOUT", "NEXARO_SANDBOX_LINT",
        "HOME", "PYTHONDONTWRITEBYTECODE",
    }
    if (
        set(values) != allowed
        or values["HOME"] != "/tmp"  # noqa: S108  # nosec B108
        or values["PYTHONDONTWRITEBYTECODE"] != "1"
    ):
        raise HTTPException(422, "Sandbox environment violates policy")
    if not NONCE.fullmatch(values["NEXARO_SANDBOX_NONCE"]):
        raise HTTPException(422, "Invalid sandbox nonce")
    if values["NEXARO_SANDBOX_LINT"] not in {"0", "1"}:
        raise HTTPException(422, "Invalid lint flag")
    timeout_text = values["NEXARO_SANDBOX_TIMEOUT"]
    if not timeout_text.isascii() or not timeout_text.isdigit():
        raise HTTPException(422, "Invalid sandbox timeout")
    timeout = int(timeout_text)
    _validate_payload(values["NEXARO_SANDBOX_PAYLOAD"])
    if not 1 <= timeout <= settings.max_timeout_seconds:
        raise HTTPException(422, "Sandbox timeout exceeds policy")


def create_app(
    settings: RunnerSettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield

    create_lock = asyncio.Lock()

    app = FastAPI(title="nexaro-docker-broker", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)

    def authorize(authorization: str | None) -> None:
        expected = f"Bearer {config.token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "No autorizado")

    async def owned(client: httpx.AsyncClient, container_id: str) -> None:
        if not CONTAINER_ID.fullmatch(container_id):
            raise HTTPException(404, "Container not found")
        response = await client.get(f"/containers/{container_id}/json")
        if response.status_code != 200:
            raise HTTPException(404, "Container not found")
        details = response.json()
        labels = (details.get("Config") or {}).get("Labels") or {}
        name = str(details.get("Name") or "").lstrip("/")
        if labels.get(LABEL) != "1" or not CONTAINER_NAME.fullmatch(name):
            raise HTTPException(404, "Container not found")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.api_route("/{path:path}", methods=["GET", "POST", "DELETE"])
    async def docker_api(path: str, request: Request,
                         authorization: str | None = Header(default=None)) -> Response:
        authorize(authorization)
        if len(path) > 160 or not path.startswith("containers/"):
            raise HTTPException(404, "Docker endpoint not allowed")
        parts = path.split("/")
        method = request.method
        params = dict(request.query_params)
        if len(request.query_params.multi_items()) != len(params):
            raise HTTPException(400, "Duplicate query parameters are not allowed")
        async with _docker_client(transport) as client:
            if path == "containers/json" and method == "GET":
                if set(params) - {"all", "filters"}:
                    raise HTTPException(400, "Query not allowed")
                filters = json.dumps({"label": [f"{LABEL}=1"]})
                upstream = await client.get(
                    "/containers/json", params={"all": "1", "filters": filters}
                )
            elif path == "containers/create" and method == "POST":
                if set(params) != {"name"} or not CONTAINER_NAME.fullmatch(params["name"]):
                    raise HTTPException(422, "Container name not allowed")
                content_length = request.headers.get("content-length")
                if content_length:
                    try:
                        declared_length = int(content_length)
                    except ValueError:
                        raise HTTPException(400, "Invalid Content-Length") from None
                    if declared_length < 0 or declared_length > MAX_BODY:
                        raise HTTPException(413, "Request too large")
                raw = bytearray()
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > MAX_BODY:
                        raise HTTPException(413, "Request too large")
                    raw.extend(chunk)
                try:
                    body = json.loads(raw)
                except ValueError:
                    raise HTTPException(400, "Invalid JSON") from None
                _validate_create(body, config)
                async with create_lock:
                    filters = json.dumps({"label": [f"{LABEL}=1"]})
                    existing = await client.get(
                        "/containers/json", params={"all": "1", "filters": filters}
                    )
                    existing.raise_for_status()
                    if len(existing.json()) >= config.max_concurrent:
                        raise HTTPException(429, "Sandbox capacity reached")
                    upstream = await client.post(
                        "/containers/create", params={"name": params["name"]}, json=body
                    )
            elif len(parts) == 3 and parts[0] == "containers":
                container_id, action = parts[1], parts[2]
                await owned(client, container_id)
                if action == "start" and method == "POST" and not params:
                    upstream = await client.post(f"/containers/{container_id}/start")
                elif action == "wait" and method == "POST" and not params:
                    upstream = await client.post(f"/containers/{container_id}/wait")
                elif action == "kill" and method == "POST" and not params:
                    upstream = await client.post(f"/containers/{container_id}/kill")
                elif action == "json" and method == "GET" and not params:
                    upstream = await client.get(f"/containers/{container_id}/json")
                elif action == "logs" and method == "GET" and set(params) == {"stdout", "stderr"}:
                    if params != {"stdout": "1", "stderr": "1"}:
                        raise HTTPException(400, "Log query not allowed")
                    upstream = await client.get(
                        f"/containers/{container_id}/logs", params={"stdout": "1", "stderr": "1"}
                    )
                elif action == "" and method == "DELETE" and set(params) == {"force", "v"}:
                    if params != {"force": "1", "v": "1"}:
                        raise HTTPException(400, "Delete query not allowed")
                    upstream = await client.delete(
                        f"/containers/{container_id}", params={"force": "1", "v": "1"}
                    )
                else:
                    raise HTTPException(404, "Docker operation not allowed")
            elif len(parts) == 2 and parts[0] == "containers" and method == "DELETE":
                container_id = parts[1]
                await owned(client, container_id)
                if params != {"force": "1", "v": "1"}:
                    raise HTTPException(400, "Delete query not allowed")
                upstream = await client.delete(
                    f"/containers/{container_id}", params={"force": "1", "v": "1"}
                )
            else:
                raise HTTPException(404, "Docker operation not allowed")
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers={"content-type": upstream.headers.get("content-type", "application/json")},
        )

    return app
