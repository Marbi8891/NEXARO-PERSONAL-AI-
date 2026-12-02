"""Configuración del runner (ADR-0041). Solo variables de entorno, validadas al arrancar."""

import re
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_MEMORY = re.compile(r"^(\d+)([kmg])$", re.IGNORECASE)
_UNITS = {"k": 1024, "m": 1024**2, "g": 1024**3}


def parse_memory(value: str) -> int:
    match = _MEMORY.match(value.strip())
    if not match:
        raise ValueError(f"Memoria no válida: {value!r} (usa p. ej. 512m o 1g)")
    return int(match.group(1)) * _UNITS[match.group(2).lower()]


class RunnerSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    # Compartido con el backend. Defensa en profundidad: el runner no publica puertos y solo
    # está en una red interna con el backend.
    token: str = Field(min_length=32, alias="NEXARO_RUNNER_TOKEN")
    # tcp://docker-broker:8101 (compose.sandbox.yaml) o unix:///var/run/docker.sock (pruebas).
    docker_host: str = Field(default="tcp://docker-broker:8101", alias="NEXARO_RUNNER_DOCKER_HOST")
    broker_token: str = Field(default="", alias="NEXARO_DOCKER_BROKER_TOKEN")
    image: str = Field(default="nexaro-sandbox-python:1", alias="NEXARO_CODE_SANDBOX_IMAGE")
    memory_limit: str = Field(default="512m", alias="NEXARO_CODE_SANDBOX_MEMORY_LIMIT")
    cpu_limit: float = Field(default=1.0, gt=0, le=4, alias="NEXARO_CODE_SANDBOX_CPU_LIMIT")
    pids_limit: int = Field(default=64, ge=16, le=512, alias="NEXARO_CODE_SANDBOX_PIDS_LIMIT")
    max_timeout_seconds: int = Field(default=60, ge=1, le=300, alias="NEXARO_CODE_MAX_TIMEOUT")
    network_disabled: bool = Field(default=True, alias="NEXARO_CODE_SANDBOX_NETWORK_DISABLED")
    max_concurrent: int = Field(default=1, ge=1, le=4, alias="NEXARO_RUNNER_MAX_CONCURRENT")

    @field_validator("memory_limit")
    @classmethod
    def _memory(cls, value: str) -> str:
        if not 64 * 1024**2 <= parse_memory(value) <= 4 * 1024**3:
            raise ValueError("NEXARO_CODE_SANDBOX_MEMORY_LIMIT debe estar entre 64m y 4g")
        return value

    @field_validator("network_disabled")
    @classmethod
    def _network(cls, value: bool) -> bool:
        # v1: no hay modo con red. Mejor no arrancar que arrancar con un aislamiento distinto
        # del que se cree tener.
        if not value:
            raise ValueError("La red en el sandbox no está soportada: deja la variable en true")
        return value

    @property
    def memory_bytes(self) -> int:
        return parse_memory(self.memory_limit)


@lru_cache
def get_settings() -> RunnerSettings:
    return RunnerSettings()  # type: ignore[call-arg]
