"""nexaro-runner (ADR-0041): API interna mínima que ejecuta código en el sandbox.

Sin puertos publicados; solo el backend la alcanza por una red interna. Dos rutas: /health y
POST /run. La petición trae archivos y un plazo; las opciones de Docker son fijas.
"""

import asyncio
import contextlib
import hmac
import logging
import re
from collections.abc import AsyncIterator
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from nexaro_runner.config import RunnerSettings, get_settings
from nexaro_runner.docker_api import DockerSandbox, PayloadTooLarge, SandboxError

logger = logging.getLogger("nexaro.runner")

SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]{1,121}$")
SAFE_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")  # sin ocultos («.env»), vacíos ni «..»
ALLOWED_SUFFIXES = (".py", ".txt", ".json", ".toml", ".cfg", ".ini", ".md")


class FileIn(BaseModel):
    path: str = Field(min_length=1, max_length=121)
    content: str = Field(max_length=200_000)

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        if (
            not SAFE_PATH.match(value)
            or not all(SAFE_PART.match(part) for part in value.split("/"))
            or not value.endswith(ALLOWED_SUFFIXES)
        ):
            raise ValueError("Ruta de archivo no permitida")
        return value


class RunRequest(BaseModel):
    files: list[FileIn] = Field(min_length=1, max_length=30)
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    lint: bool = True

    @field_validator("files")
    @classmethod
    def _unique(cls, value: list[FileIn]) -> list[FileIn]:
        if len({f.path for f in value}) != len(value):
            raise ValueError("Rutas de archivo repetidas")
        return value


def create_app(
    settings: RunnerSettings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> FastAPI:
    settings = settings or get_settings()
    sandbox = DockerSandbox(settings, transport)
    slots = asyncio.Semaphore(settings.max_concurrent)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            removed = await sandbox.cleanup_stale()
            if removed:
                logger.warning("sandbox: %d contenedores huérfanos eliminados", removed)
        except (httpx.HTTPError, OSError) as exc:  # Docker aún no listo: /run lo dirá
            logger.warning("sandbox: limpieza inicial fallida (%s)", type(exc).__name__)
        yield

    app = FastAPI(title="nexaro-runner", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)  # fmt: skip

    def authorize(authorization: Annotated[str | None, Header()] = None) -> None:
        expected = f"Bearer {settings.token}"
        if authorization is None or not hmac.compare_digest(
            authorization.encode(), expected.encode()
        ):
            raise HTTPException(status_code=401, detail="No autorizado")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/run", dependencies=[Depends(authorize)])
    async def run(body: RunRequest) -> dict[str, Any]:
        if slots.locked():
            raise HTTPException(
                status_code=429, detail="Sandbox ocupado", headers={"Retry-After": "5"}
            )
        async with slots:
            try:
                result = await sandbox.run(
                    [f.model_dump() for f in body.files], body.timeout_seconds, body.lint
                )
            except PayloadTooLarge as exc:
                raise HTTPException(status_code=413, detail=str(exc)) from exc
            except SandboxError as exc:
                logger.error("sandbox: %s", exc)
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        logger.info(
            "sandbox run exit=%s timeout=%s oom=%s tests=%s passed=%s duration=%.2fs",
            result.exit_code, result.timed_out, result.oom_killed, result.tests, result.passed,
            result.duration_seconds,
        )  # fmt: skip
        return result.to_dict()

    return app
