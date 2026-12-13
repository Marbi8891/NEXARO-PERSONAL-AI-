"""Servidor efímero (BD temporal, proveedor de IA falso) para tests/frontend/e2e.mjs.

Requiere PYTHONPATH con packages/ y apps/api (lo fija run.sh).
"""

import asyncio
import os
import re
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import uvicorn

from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.schemas import CompletionRequest, CompletionResult, InferenceMetrics, StreamChunk
from nexaro_api.bootstrap import migrate
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity import create_user
from products.control_center.controller import Config, Journal, Lifecycle, Service, bind
from tests.control_fakes import FakeClock, FakeDocker

# NEXARO_E2E_PORT: en Windows Hyper-V reserva rangos (p. ej. 8751-8850) y 8765 puede no estar libre.
PORT = int(os.environ.get("NEXARO_E2E_PORT", "8765"))
ORIGIN = f"http://127.0.0.1:{PORT}"
PASSWORD = "correct-horse-battery"


class FakeProvider:
    name = "fake"
    timeouts_left = 1  # «TIMEOUT-UNA-VEZ»: el primer intento agota el tiempo, el segundo responde

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        asked = request.messages[-1].content
        if "TIMEOUT-UNA-VEZ" in asked and FakeProvider.timeouts_left:
            from ai_gateway.errors import ProviderTimeoutError

            FakeProvider.timeouts_left -= 1
            raise ProviderTimeoutError("http://ollama:11434 agotó el tiempo")
        if "Extrae los requisitos" in asked:  # Fábrica (ADR-0036): formato de líneas
            reply = (
                "Requisitos:\nF: Reservar cita online\nNF: Accesible <b>WCAG</b>\nP: ¿Pagos online?"
            )
            return CompletionResult(content=reply, model=request.model, provider="fake")
        if "Extrae los datos de la oferta" in asked:  # Career Assistant (ADR-0037)
            reply = (
                "EMPRESA: Acme <b>Logística</b>\nPUESTO: Auxiliar administrativo\n"
                "MODALIDAD: presencial\nSALARIO: 18.000-21.000\n"
                "O | experiencia | 1 año en administración\nV | herramienta | Excel\nbasura"
            )
            return CompletionResult(content=reply, model=request.model, provider="fake")
        if "Para cada requisito, indica" in asked:
            first = re.search(r"^P(\d+) ", asked, re.M)
            reply = "\n".join(
                f"R{n} | cumple | P{first.group(1)} | <i>visto</i>"
                if first
                else f"R{n} | sin_datos | - |"
                for n in re.findall(r"^R(\d+) \(", asked, re.M)
            )
            return CompletionResult(content=reply, model=request.model, provider="fake")
        if "Desglosa el trabajo" in asked:
            reply = "Desarrollo | Formulario de reserva | 6\nPruebas | Pruebas E2E | 3,5"
            return CompletionResult(content=reply, model=request.model, provider="fake")
        # Devuelve HTML a propósito: el frontend debe mostrarlo como texto.
        return CompletionResult(
            content="Hola <b>mundo</b> desde el modelo falso", model=request.model, provider="fake"
        )

    async def health(self) -> bool:
        return True

    def __init__(self) -> None:
        self.installed: list[tuple[str, str]] = [("qwen2.5:3b", "3B"), ("llama3.2:latest", "3B")]

    async def show_model(self, model: str) -> dict[str, Any]:
        """Como Ollama `/api/show` (registro de modelos, APEX A3)."""
        return {"context_length": 32768, "capabilities": ["completion", "tools"], "family": "qwen2"}

    async def loaded_models(self) -> list[dict[str, Any]]:
        """Uno «cargado» en CPU, como lo informaría Ollama `/api/ps` (panel Operaciones)."""
        return [
            {
                "name": "qwen2.5:3b",
                "size_bytes": 2_400_000_000,
                "vram_bytes": 0,
                "expires_at": "2026-11-30T12:05:00Z",
                "parameter_size": "3B",
            }
        ]

    async def list_models(self) -> list[dict[str, Any]]:
        """Modelos «instalados» del proveedor falso (para el selector de modelo)."""
        return [
            {"name": name, "size_bytes": 1, "parameter_size": size, "quantization": None}
            for name, size in self.installed
        ]

    async def pull_model(self, model: str) -> AsyncIterator[dict[str, Any]]:
        """Descarga simulada (ADR-0033): «no-existe» falla como lo haría Ollama."""
        from ai_gateway.errors import ModelNotAvailableError

        yield {"status": "pulling manifest", "total": None, "completed": None}
        if model.startswith("no-existe"):
            raise ModelNotAvailableError("Ese modelo no existe en la biblioteca de Ollama.")
        for done in (2_000_000_000, 4_000_000_000):
            await asyncio.sleep(0.1)
            yield {"status": "downloading", "total": 4_000_000_000, "completed": done}
        self.installed = [*self.installed, (model, "4B")]
        yield {"status": "success", "total": None, "completed": None}

    async def delete_model(self, model: str) -> bool:
        before = len(self.installed)
        self.installed = [m for m in self.installed if m[0] != model]
        return len(self.installed) < before

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        """Streaming de pruebas: «lento» genera durante varios segundos (para probar «Detener»)
        y «codigo» devuelve Markdown con un bloque de código y HTML que debe verse como texto."""
        asked = request.messages[-1].content
        if "sinmemoria" in asked:
            from ai_gateway.errors import ProviderResourceError

            raise ProviderResourceError("http://ollama:11434 model requires more system memory")
        if "lento" in asked:
            for _ in range(200):
                yield StreamChunk(content="parte ")
                await asyncio.sleep(0.05)
        elif "quemodelo" in asked:
            yield StreamChunk(
                content=f"respondo con {request.model} (temperatura {request.temperature})"
            )
        elif "codigo" in asked:
            for piece in ["**Hola** con `x`\n\n", "```py\nprint(1)\n", "```\n", "<b>x</b>"]:
                yield StreamChunk(content=piece)
        else:
            for piece in ["Hola <b>mundo</b> ", "desde el modelo ", "falso"]:
                yield StreamChunk(content=piece)
        yield StreamChunk(done=True, metrics=InferenceMetrics(ttft_ms=1.0, tokens=3))


async def fake_fetch_offer(url: str, **_: Any) -> Any:
    """Empleo (ADR-0038): sin red en las pruebas; una página con JobPosting simulada."""
    from products.career.fetch import FetchedOffer, OfferFetchError

    if "bloqueada" in url:
        raise OfferFetchError(
            "La web no deja leer la oferta sin iniciar sesión: pega el texto", "url_blocked"
        )
    text = "Auxiliar administrativo\nEmpresa: Acme\n\n" + "Atención al cliente y facturación. " * 12
    return FetchedOffer(
        url=url,
        text=text,
        fields={"title": "Auxiliar administrativo", "company": "Acme"},
        method="jobposting",
    )


def start_controller(state: Path) -> str:
    """Controller REAL (protocolo, cerrojo, verificación, diario) sobre un Docker falso: las
    pruebas del frontend recorren Sistema y Backups sin tocar contenedores de verdad."""
    import hashlib
    import threading

    backups = state / "backups"
    folder = backups / "nexaro-20261207-013604-daily"
    folder.mkdir(parents=True)
    (folder / "nexaro.db").write_bytes(b"db")
    (folder / "SHA256SUMS").write_text(f"{hashlib.sha256(b'db').hexdigest()}  nexaro.db\n")
    (folder / "manifest.json").write_text(
        '{"created_at": "2026-12-07T01:36:04Z", "reason": "daily", '
        '"database": {"schema_version": 24}}'
    )
    config = Config(
        socket_path=state / "controller.sock",
        peer_uid=os.getuid(),
        services=("ollama", "nexaro-executor", "nexaro-backend"),
        self_name="nexaro-controller",
        state_dir=state,
        port=0,
        backups_dir=backups,
        action_timeout=30.0,
    )
    docker = FakeDocker(list(config.services))
    docker.log_lines = [
        {"ts": "2026-12-07T10:00:00Z", "stream": "stderr", "text": "level=ERROR msg=fallo"},
        {"ts": "2026-12-07T10:00:01Z", "stream": "stdout", "text": "fallo de prueba"},
    ]
    clock = FakeClock()  # sin esperas reales: el Docker falso avanza en cada comprobación
    lifecycle = Lifecycle(
        config,
        docker,  # type: ignore[arg-type]
        Journal(state / "journal.jsonl"),
        sleep=clock.sleep,
        clock=clock,
    )
    server = bind(config.socket_path)
    service = Service(config, lifecycle)
    threading.Thread(target=service.serve_forever, args=(server,), daemon=True).start()
    return str(config.socket_path)


def main() -> None:
    repo = Path(os.environ["REPO"])
    controller_socket = start_controller(Path(tempfile.mkdtemp()))
    settings = Settings(
        database_path=Path(tempfile.mkdtemp()) / "e2e.db",
        frontend_path=repo / "frontend",
        allowed_origins=frozenset({ORIGIN}),
        # Control Center: muestreo real cada 2 s para que haya series y alertas que ver.
        CONTROL_SAMPLE_SECONDS=2,
        CONTROLLER_SOCKET=controller_socket,
        CONTROLLER_ACTION_TIMEOUT=30,
    )
    database = Database(settings.database_path)
    migrate(database)
    accounts: list[tuple[str, str, bool]] = [
        ("admin@x.io", "admin", True),
        # Administrador propio de browser.mjs (Chromium real): da de alta su TOTP allí, así el
        # E2E puede probar el alta obligatoria de admin@x.io desde cero.
        ("studio@x.io", "admin", True),
        ("user@x.io", "user", True),
        ("pend@x.io", "user", False),
        # Solo para los escenarios de Studio 2.0 de browser.mjs: no comparte el historial ni el
        # límite de mensajes por minuto con las demás cuentas.
        ("ui@x.io", "user", True),
    ]
    with database.connect() as db:
        for email, role, approved in accounts:
            user_id = create_user(db, email, PASSWORD, approved=approved)
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
    # Detrás de un Gateway real: el selector de modelo y su comprobación son los de producción.
    gateway = Gateway({"fake": FakeProvider()}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    from products.career import fetch

    fetch.fetch_offer = fake_fetch_offer
    app: Any = create_app(settings, chat_provider=gateway)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
