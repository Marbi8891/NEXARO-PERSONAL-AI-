"""Narrow Docker API broker for the ephemeral NEXARO code sandbox.

The runner cannot address Docker directly. This service exposes only the exact lifecycle
operations needed by DockerSandbox and validates every create request before forwarding it.
"""
from __future__ import annotations

import hmac
import json
import os
import re
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

LABEL = "nexaro.sandbox"
CONTAINER_ID = re.compile(r"^[a-f0-9]{12,64}$")
NAME = re.compile(r"^nexaro-sbx-[a-f0-9]{12}$")
NONCE = re.compile(r"^[a-f0-9]{32}$")
ALLOWED_CREATE_KEYS = {
    "Image", "Cmd", "Env", "User", "WorkingDir", "NetworkDisabled",
    "AttachStdin", "OpenStdin", "Tty", "Labels", "HostConfig",
}
ALLOWED_HOST_KEYS = {
    "NetworkMode", "ReadonlyRootfs", "Privileged", "CapDrop", "SecurityOpt",
    "Memory", "MemorySwap", "NanoCpus", "PidsLimit", "IpcMode", "Tmpfs",
    "Binds", "Mounts", "Devices", "Ulimits", "LogConfig", "AutoRemove",
    "RestartPolicy",
}
ALLOWED_ENV_KEYS = {
    "NEXARO_SANDBOX_PAYLOAD", "NEXARO_SANDBOX_NONCE",
    "NEXARO_SANDBOX_TIMEOUT", "NEXARO_SANDBOX_LINT",
    "HOME", "PYTHONDONTWRITEBYTECODE",
}


class Broker:
    def __init__(
        self,
        *,
        socket_path: str,
        token: str,
        image: str,
        memory_bytes: int,
        cpu_nanos: int,
        pids_limit: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if len(token) < 32:
            raise ValueError("NEXARO_DOCKER_BROKER_TOKEN debe tener al menos 32 caracteres")
        self.token = token
        self.image = image
        self.memory_bytes = memory_bytes
        self.cpu_nanos = cpu_nanos
        self.pids_limit = pids_limit
        kwargs: dict[str, Any] = {"base_url": "http://docker", "timeout": 30}
        if transport is not None:
            kwargs["transport"] = transport
        else:
            kwargs["transport"] = httpx.AsyncHTTPTransport(uds=socket_path)
        self.client = httpx.AsyncClient(**kwargs)
        self.managed: set[str] = set()

    async def close(self) -> None:
        await self.client.aclose()

    def validate_create(self, body: Any, name: str) -> None:
        if not NAME.fullmatch(name) or not isinstance(body, dict):
            raise HTTPException(400, "Solicitud de creación no válida")
        if set(body) != ALLOWED_CREATE_KEYS:
            raise HTTPException(400, "Campos de creación no permitidos")
        if (
            body["Image"] != self.image
            or body["Cmd"] != ["python", "-I", "-B", "/opt/nexaro/run.py"]
            or body["User"] != "65534:65534"
            or body["WorkingDir"] != "/tmp"
            or body["NetworkDisabled"] is not True
            or body["AttachStdin"] is not False
            or body["OpenStdin"] is not False
            or body["Tty"] is not False
            or body["Labels"] != {LABEL: "1"}
        ):
            raise HTTPException(400, "Configuración del sandbox no permitida")
        env = body["Env"]
        if not isinstance(env, list) or len(env) != len(ALLOWED_ENV_KEYS):
            raise HTTPException(400, "Variables del sandbox no válidas")
        parsed: dict[str, str] = {}
        for item in env:
            if not isinstance(item, str) or "=" not in item:
                raise HTTPException(400, "Variable del sandbox no válida")
            key, value = item.split("=", 1)
            if key in parsed:
                raise HTTPException(400, "Variable del sandbox duplicada")
            parsed[key] = value
        if set(parsed) != ALLOWED_ENV_KEYS:
            raise HTTPException(400, "Variables del sandbox no permitidas")
        if (
            len(parsed["NEXARO_SANDBOX_PAYLOAD"]) > 120_000
            or not NONCE.fullmatch(parsed["NEXARO_SANDBOX_NONCE"])
            or not parsed["NEXARO_SANDBOX_TIMEOUT"].isdigit()
            or not 1 <= int(parsed["NEXARO_SANDBOX_TIMEOUT"]) <= 300
            or parsed["NEXARO_SANDBOX_LINT"] not in {"0", "1"}
            or parsed["HOME"] != "/tmp"
            or parsed["PYTHONDONTWRITEBYTECODE"] != "1"
        ):
            raise HTTPException(400, "Parámetros del sandbox no válidos")
        host = body["HostConfig"]
        if not isinstance(host, dict) or set(host) != ALLOWED_HOST_KEYS:
            raise HTTPException(400, "Opciones Docker no permitidas")
        expected = {
            "NetworkMode": "none",
            "ReadonlyRootfs": True,
            "Privileged": False,
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "Memory": self.memory_bytes,
            "MemorySwap": self.memory_bytes,
            "NanoCpus": self.cpu_nanos,
            "PidsLimit": self.pids_limit,
            "IpcMode": "none",
            "Tmpfs": {"/tmp": "rw,noexec,nosuid,nodev,size=64m,mode=1777"},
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
        if host != expected:
            raise HTTPException(400, "Límites de aislamiento no coinciden con la política")

    async def docker(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return await self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Docker no está disponible") from exc

    async def is_safe_container(self, container_id: str) -> bool:
        if not CONTAINER_ID.fullmatch(container_id):
            return False
        response = await self.docker("GET", f"/containers/{container_id}/json")
        if not response.is_success:
            return False
        data = response.json()
        config = data.get("Config") or {}
        host = data.get("HostConfig") or {}
        return (
            config.get("Image") == self.image
            and (config.get("Labels") or {}).get(LABEL) == "1"
            and config.get("User") == "65534:65534"
            and config.get("Cmd") == ["python", "-I", "-B", "/opt/nexaro/run.py"]
            and host.get("NetworkMode") == "none"
            and host.get("ReadonlyRootfs") is True
            and host.get("Privileged") is False
            and host.get("CapDrop") == ["ALL"]
            and "no-new-privileges" in (host.get("SecurityOpt") or [])
            and host.get("Memory") == self.memory_bytes
            and host.get("MemorySwap") == self.memory_bytes
            and host.get("NanoCpus") == self.cpu_nanos
            and host.get("PidsLimit") == self.pids_limit
            and host.get("Binds") in (None, [])
            and not data.get("Mounts")
            and not host.get("Devices")
        )

    async def hydrate(self) -> None:
        response = await self.docker("GET", "/containers/json", params={"all": "1"})
        if response.is_success:
            for item in response.json():
                container_id = str(item.get("Id", ""))
                if (
                    item.get("Image") == self.image
                    and (item.get("Labels") or {}).get(LABEL) == "1"
                    and await self.is_safe_container(container_id)
                ):
                    self.managed.add(container_id)

    def require_managed(self, container_id: str) -> None:
        if not CONTAINER_ID.fullmatch(container_id) or container_id not in self.managed:
            raise HTTPException(404, "Contenedor no gestionado")

    async def close_response(self, response: httpx.Response) -> Response:
        media = response.headers.get("content-type", "application/json")
        return Response(
            content=response.content, status_code=response.status_code, media_type=media
        )


def create_app(
    *,
    socket_path: str | None = None,
    token: str | None = None,
    image: str | None = None,
    memory_bytes: int | None = None,
    cpu_nanos: int | None = None,
    pids_limit: int | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    socket_path = socket_path or os.getenv("DOCKER_BROKER_SOCKET", "/var/run/docker.sock")
    token = token or os.getenv("NEXARO_DOCKER_BROKER_TOKEN", "")
    image = image or os.getenv("NEXARO_CODE_SANDBOX_IMAGE", "nexaro-sandbox-python:1")
    if memory_bytes is None:
        raw_memory = os.getenv("NEXARO_CODE_SANDBOX_MEMORY_LIMIT", "512m").strip().lower()
        match = re.fullmatch(r"(\d+)([mg])", raw_memory)
        if not match:
            raise ValueError("NEXARO_CODE_SANDBOX_MEMORY_LIMIT no válido")
        memory_bytes = int(match.group(1)) * (1024**2 if match.group(2) == "m" else 1024**3)
    cpu_nanos = cpu_nanos or int(
        float(os.getenv("NEXARO_CODE_SANDBOX_CPU_LIMIT", "1")) * 1_000_000_000
    )
    pids_limit = pids_limit or int(os.getenv("NEXARO_CODE_SANDBOX_PIDS_LIMIT", "64"))
    broker = Broker(
        socket_path=socket_path, token=token, image=image, memory_bytes=memory_bytes,
        cpu_nanos=cpu_nanos, pids_limit=pids_limit, transport=transport,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await broker.hydrate()
        except HTTPException:
            pass
        yield
        await broker.close()

    app = FastAPI(title="nexaro-docker-broker", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)

    async def authorize(authorization: str | None = Header(default=None)) -> None:
        expected = f"Bearer {broker.token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "No autorizado")

    @app.get("/_ping")
    async def ping() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/containers/json", dependencies=[Depends(authorize)])
    async def list_containers(request: Request) -> Response:
        params = dict(request.query_params)
        if set(params) - {"all", "filters"} or params.get("all") != "1":
            raise HTTPException(400, "Consulta de contenedores no permitida")
        try:
            filters = json.loads(params.get("filters", "{}"))
        except json.JSONDecodeError:
            raise HTTPException(400, "Filtro no válido") from None
        if filters not in ({}, {"label": [f"{LABEL}=1"]}):
            raise HTTPException(400, "Filtro de contenedores no permitido")
        response = await broker.docker("GET", "/containers/json", params={"all": "1"})
        if not response.is_success:
            return await broker.close_response(response)
        allowed = []
        for item in response.json():
            container_id = str(item.get("Id", ""))
            if (
                item.get("Image") == broker.image
                and (item.get("Labels") or {}).get(LABEL) == "1"
                and await broker.is_safe_container(container_id)
            ):
                broker.managed.add(container_id)
                allowed.append(item)
        return JSONResponse(allowed)

    @app.post("/containers/create", dependencies=[Depends(authorize)])
    async def create_container(request: Request) -> Response:
        params = dict(request.query_params)
        if set(params) != {"name"}:
            raise HTTPException(400, "Parámetros de creación no permitidos")
        raw_body = await request.body()
        if len(raw_body) > 140_000:
            raise HTTPException(413, "Solicitud demasiado grande")
        try:
            body = json.loads(raw_body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(400, "JSON no válido") from None
        broker.validate_create(body, params["name"])
        response = await broker.docker("POST", "/containers/create", params=params, json=body)
        if response.is_success:
            container_id = str(response.json().get("Id", ""))
            if not CONTAINER_ID.fullmatch(container_id):
                raise HTTPException(502, "Docker devolvió un identificador no válido")
            broker.managed.add(container_id)
        return await broker.close_response(response)

    @app.post("/containers/{container_id}/{action}", dependencies=[Depends(authorize)])
    async def container_action(container_id: str, action: str, request: Request) -> Response:
        broker.require_managed(container_id)
        if action not in {"start", "wait", "kill"} or request.query_params:
            raise HTTPException(404, "Operación no permitida")
        if await request.body():
            raise HTTPException(400, "No se admite cuerpo en esta operación")
        response = await broker.docker("POST", f"/containers/{container_id}/{action}")
        return await broker.close_response(response)

    @app.get("/containers/{container_id}/json", dependencies=[Depends(authorize)])
    async def inspect_container(container_id: str, request: Request) -> Response:
        broker.require_managed(container_id)
        if request.query_params:
            raise HTTPException(400, "Parámetros no permitidos")
        response = await broker.docker("GET", f"/containers/{container_id}/json")
        if response.is_success:
            data = response.json()
            if (
                data.get("Config", {}).get("Image") != broker.image
                or (data.get("Config", {}).get("Labels") or {}).get(LABEL) != "1"
            ):
                broker.managed.discard(container_id)
                raise HTTPException(404, "Contenedor no gestionado")
        return await broker.close_response(response)

    @app.get("/containers/{container_id}/logs", dependencies=[Depends(authorize)])
    async def logs_container(container_id: str, request: Request) -> Response:
        broker.require_managed(container_id)
        params = dict(request.query_params)
        if params != {"stdout": "1", "stderr": "1"}:
            raise HTTPException(400, "Consulta de logs no permitida")
        response = await broker.docker("GET", f"/containers/{container_id}/logs", params=params)
        return Response(content=response.content, status_code=response.status_code,
                        media_type=response.headers.get("content-type", "application/octet-stream"))

    @app.delete("/containers/{container_id}", dependencies=[Depends(authorize)])
    async def delete_container(container_id: str, request: Request) -> Response:
        broker.require_managed(container_id)
        params = dict(request.query_params)
        if params != {"force": "1", "v": "1"}:
            raise HTTPException(400, "Parámetros de borrado no permitidos")
        response = await broker.docker("DELETE", f"/containers/{container_id}", params=params)
        if response.is_success or response.status_code == 404:
            broker.managed.discard(container_id)
        return await broker.close_response(response)

    return app
