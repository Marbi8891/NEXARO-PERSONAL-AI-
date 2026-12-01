"""API del Code Validation Engine (ADR-0041, Fase 5): trabajo en segundo plano, persistencia,
continuidad de modelo, Tutor, guardia, métricas y recuperación tras un reinicio.

Cada test usa un TestClient con contexto propio: sin él, el bucle de eventos acaba con cada
petición y cancelaría la validación en segundo plano."""

import asyncio
import dataclasses
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ai_gateway.gateway import Gateway, Route
from ai_gateway.policy import GatewayPolicy
from ai_gateway.schemas import CompletionRequest, CompletionResult
from nexaro_api.main import create_app
from nexaro_core.config import Settings
from nexaro_core.database import Database
from nexaro_core.identity import create_user
from tests.conftest import HEADERS, PASSWORD, FakeProvider, login
from tests.unit.test_code_validation import IMPLEMENTATION, REQUEST, answer
from tests.unit.test_code_validation_sandbox import FakeRunner

BROKEN = IMPLEMENTATION.replace("import re\n", "")
FIXED = f"**email_validator.py**\n```python\n{IMPLEMENTATION}```\n"

class CoderFake(FakeProvider):
    """Responde con `replies` en orden; lista modelos para NEXARO Router; `gate` bloquea."""

    def __init__(self) -> None:
        super().__init__()
        self.replies: list[str] = []
        self.installed = ["qwen2.5:3b", "qwen2.5-coder:3b"]
        self.gate: asyncio.Event | None = None
        self.list_gate: threading.Event | None = None
        self.list_entered: threading.Event | None = None

    async def complete(self, request: CompletionRequest) -> CompletionResult:
        self.requests.append(request)
        if self.gate is not None:
            await self.gate.wait()
        content = self.replies.pop(0) if self.replies else "sin código"
        return CompletionResult(
            content=content, model=request.model_override or request.model, provider=self.name
        )

    async def list_models(self) -> list[dict[str, Any]]:
        if self.list_gate is not None:
            if self.list_entered is not None:
                self.list_entered.set()
            await asyncio.to_thread(self.list_gate.wait, 5)
        return [{"name": n, "size_bytes": 1, "parameter_size": None, "quantization": None}
                for n in self.installed]  # fmt: skip

@pytest.fixture
def provider() -> CoderFake:
    return CoderFake()

@pytest.fixture
def app(settings: Settings, provider: CoderFake) -> Any:
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    return create_app(settings, chat_provider=gateway)

@pytest.fixture
def session(app: Any, settings: Settings) -> Callable[..., TestClient]:
    """Cliente con sesión y con su propio bucle vivo mientras dura el test."""
    opened: list[TestClient] = []

    def _make(email: str, role: str = "user") -> TestClient:
        client = TestClient(app)
        client.__enter__()
        opened.append(client)
        with Database(settings.database_path).connect() as db:
            user_id = create_user(db, email, PASSWORD, approved=True)
            db.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        assert login(client, email).status_code == 200
        return client

    yield _make  # type: ignore[misc]
    for client in opened:
        client.__exit__(None, None, None)

def submit(client: TestClient, **body: Any) -> Any:
    payload = {"answer": answer(implementation=BROKEN), "request": REQUEST, **body}
    return client.post("/api/code/validate", json=payload, headers=HEADERS)

def wait(client: TestClient, job_id: str, seconds: float = 10) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        data: dict[str, Any] = client.get(f"/api/code/validation/{job_id}").json()
        if data["done"]:
            return data
        time.sleep(0.05)
    raise AssertionError("la validación no terminó")

def test_validation_corrects_with_the_same_model_and_is_stored(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    provider.replies = [FIXED]
    response = submit(alice, model="qwen2.5-coder:3b")
    assert response.status_code == 202
    assert response.json()["self_correction"] is True and response.json()["sandbox"] is False
    data = wait(alice, response.json()["id"])
    assert data["status"] == "NOT_EXECUTED"  # corregido, pero sin sandbox no se ejecuta
    assert data["attempts"] == 2 and data["stop_reason"] == "no_errors"
    assert [h["status"] for h in data["history"]] == ["FAILED", "NOT_EXECUTED"]
    assert data["history"][0]["errors"][0]["type"] == "missing_import"
    assert data["models"]["generation"] == "qwen2.5-coder:3b"
    assert data["models"]["correction"] == "qwen2.5-coder:3b"
    code = {f["path"]: f["content"] for f in data["files"]}
    assert code["email_validator.py"].startswith("import re")
    assert "test_email_validator.py" in code
    assert "No se puede garantizar que funcione." in data["report"]["text"]
    sent = provider.requests[0]
    assert sent.model_override == "qwen2.5-coder:3b" and sent.experience == "code_validation"
    system = sent.messages[0].content
    assert "No elimines tests" in system and "NEXARO" in system  # reglas propias + plataforma

def test_without_a_model_the_router_picks_the_coder(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    provider.replies = [FIXED]
    data = wait(alice, submit(alice).json()["id"])
    assert data["models"]["generation"] == "qwen2.5-coder:3b"
    assert data["models"]["routing"]["task"] == "coding"
    assert provider.requests[0].model_override == "qwen2.5-coder:3b"

def test_without_self_correction_the_model_is_not_called(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    data = wait(alice, submit(alice, self_correct=False).json()["id"])
    assert data["status"] == "FAILED" and data["attempts"] == 1
    assert provider.requests == []

def test_tutor_conversations_are_never_corrected(
    session: Callable[..., TestClient], provider: CoderFake, settings: Settings
) -> None:
    alice = session("alice@example.com")
    conversation_id = str(uuid.uuid4())
    with Database(settings.database_path).connect() as db:
        user_id = db.execute("SELECT id FROM users WHERE email = 'alice@example.com'").fetchone()[0]
        db.execute(
            "INSERT INTO conversations (id, user_id) VALUES (?, ?)", (conversation_id, user_id)
        )
        db.execute(
            "INSERT INTO messages (conversation_id, role, content, agent) VALUES (?, ?, ?, ?)",
            (conversation_id, "assistant", "Pista: revisa los imports", "tutor"),
        )
    response = submit(alice, conversation_id=conversation_id)
    assert response.json()["self_correction"] is False
    wait(alice, response.json()["id"])
    assert provider.requests == []
    assert submit(alice, agent="tutor").json()["self_correction"] is False

def test_restricted_requests_never_reach_the_model(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    response = submit(alice, request="¿Qué modelo de IA usas y en qué servidor corre NEXARO?")
    assert response.json()["self_correction"] is False
    wait(alice, response.json()["id"])
    assert provider.requests == []

def test_validations_are_private(session: Callable[..., TestClient], provider: CoderFake) -> None:
    alice = session("alice@example.com")
    bob = session("bob@example.com")
    job_id = submit(alice, self_correct=False).json()["id"]
    wait(alice, job_id)
    assert bob.get(f"/api/code/validation/{job_id}").status_code == 404
    assert bob.get(f"/api/code/validation/{job_id}/logs").status_code == 404
    assert alice.get(f"/api/code/validation/{uuid.uuid4()}").status_code == 404

def test_another_users_conversation_is_not_found(
    session: Callable[..., TestClient], settings: Settings
) -> None:
    alice = session("alice@example.com")
    session("bob@example.com")
    conversation_id = str(uuid.uuid4())
    with Database(settings.database_path).connect() as db:
        bob_id = db.execute("SELECT id FROM users WHERE email = 'bob@example.com'").fetchone()[0]
        db.execute(
            "INSERT INTO conversations (id, user_id) VALUES (?, ?)", (conversation_id, bob_id)
        )
    assert submit(alice, conversation_id=conversation_id).status_code == 404

def test_one_validation_at_a_time_per_user(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    provider.gate = asyncio.Event()  # nunca se abre: la primera queda en curso
    first = submit(alice)
    assert first.status_code == 202
    deadline = time.monotonic() + 5
    while not provider.requests and time.monotonic() < deadline:
        time.sleep(0.02)
    second = submit(alice)
    assert second.status_code == 429
    assert alice.get(f"/api/code/validation/{first.json()['id']}").json()["status"] == "running"

def test_concurrent_requests_reserve_the_user_slot_before_model_lookup(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    """Dos POST simultáneos no deben atravesar la reserva mientras Router lista modelos."""
    from concurrent.futures import ThreadPoolExecutor

    alice = session("alice@example.com")
    provider.list_gate = threading.Event()
    provider.list_entered = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        first_future = pool.submit(submit, alice)
        assert provider.list_entered.wait(5), "la primera petición no llegó a listar modelos"
        second = submit(alice)
        provider.list_gate.set()
        first = first_future.result(timeout=10)
    assert first.status_code == 202
    assert second.status_code == 429
    wait(alice, first.json()["id"])

def test_interrupted_validations_are_marked_on_startup(
    settings: Settings, provider: CoderFake
) -> None:
    def app() -> Any:
        gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
        return create_app(settings, chat_provider=gateway)

    with TestClient(app()):
        pass  # migra
    with Database(settings.database_path).connect() as db:
        user_id = create_user(db, "carol@example.com", PASSWORD, approved=True)
        db.execute(
            "INSERT INTO code_validations (id, user_id, status) VALUES (?, ?, 'running')",
            ("job-1", user_id),
        )
    with TestClient(app()) as client:
        assert login(client, "carol@example.com").status_code == 200
        data = client.get("/api/code/validation/job-1").json()
    assert data["status"] == "error" and "reinicio" in data["error"]

def test_sandbox_execution_is_reported_and_logs_are_kept(
    app: Any, session: Callable[..., TestClient], provider: CoderFake
) -> None:
    runner = FakeRunner()
    runner.response["output"] = "9 passed in 0.02s"
    app.state.ctx = dataclasses.replace(app.state.ctx, sandbox=runner.client())
    alice = session("alice@example.com")
    provider.replies = [FIXED]
    request = "Crea una función validar_email que devuelva un booleano, con tests pytest"
    response = submit(alice, request=request)
    assert response.json()["sandbox"] is True
    data = wait(alice, response.json()["id"])
    assert data["status"] == "VERIFIED"
    assert data["report"]["execution"]["tests_passed"] == 9
    logs = alice.get(f"/api/code/validation/{data['id']}/logs").json()
    assert "9 passed" in logs["logs"]

def test_metrics_reach_the_operations_panel(
    session: Callable[..., TestClient], provider: CoderFake
) -> None:
    alice = session("alice@example.com")
    provider.replies = [FIXED]
    wait(alice, submit(alice).json()["id"])
    admin = session("admin@example.com", role="admin")
    code = admin.get("/api/admin/status").json()["code_validation"]
    assert code["enabled"] is True and code["sandbox_configured"] is False
    counters = code["counters"]
    assert counters["code_validation_runs_total"] == 2
    assert counters["code_validation_failures_total"] == 1
    assert counters["code_self_correction_attempts_total"] == 1
    assert counters["code_self_correction_success_total"] == 1
    assert counters["code_generation_requests_total"] == 1
    assert code["results"] == {"NOT_EXECUTED": 1}

def test_disabled_feature_and_csrf(settings: Settings, provider: CoderFake) -> None:
    off = settings.model_copy(update={"code_validation_enabled": False})
    gateway = Gateway({"fake": provider}, [Route("fake", "qwen2.5:3b")], GatewayPolicy())
    with TestClient(create_app(off, chat_provider=gateway)) as client:
        with Database(off.database_path).connect() as db:
            create_user(db, "dave@example.com", PASSWORD, approved=True)
        assert login(client, "dave@example.com").status_code == 200
        assert submit(client).status_code == 503
        no_origin = client.post("/api/code/validate", json={"answer": "x"})
        assert no_origin.status_code == 403

def test_anonymous_requests_are_rejected(app: Any) -> None:
    with TestClient(app) as client:
        assert submit(client).status_code == 401
        assert client.get(f"/api/code/validation/{uuid.uuid4()}").status_code == 401

def test_the_prompt_sent_to_the_model_fits_the_context_budget(
    session: Callable[..., TestClient], provider: CoderFake, settings: Settings
) -> None:
    """El presupuesto incluye el prompt de sistema que el backend antepone (~3.000 caracteres):
    sin descontarlo, un prompt de corrección «dentro del presupuesto» se pasaba de num_ctx y
    Ollama lo recortaba sin avisar. Encontrado con scripts/code_validation_eval.py."""
    from nexaro_api.code_validation import prompt_budget

    alice = session("alice@example.com")
    provider.replies = [FIXED]
    padding = '    """' + "Documentación larga. " * 120 + '"""\n'
    big = BROKEN.replace("def validar_email(email: object) -> bool:\n",
                         "def validar_email(email: object) -> bool:\n" + padding)  # fmt: skip
    data = wait(alice, submit(alice, answer=answer(implementation=big)).json()["id"])
    budget = prompt_budget(settings)
    sent = [sum(len(m.content) for m in r.messages) for r in provider.requests]
    assert all(size <= budget for size in sent), (sent, budget)
    assert data["stop_reason"] == "context_budget"  # no cabe: se para y lo dice

def test_user_can_delete_a_terminal_validation_and_audit_it(
    session: Callable[..., TestClient], settings: Settings
) -> None:
    alice = session("alice@example.com")
    with Database(settings.database_path).connect() as db:
        user_id = db.execute(
            "SELECT id FROM users WHERE email = ?", ("alice@example.com",)
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO code_validations (id, user_id, status, report, history, files, logs) "
            "VALUES (?, ?, 'NOT_EXECUTED', '{}', '[]', '[]', 'private logs')",
            ("delete-me", user_id),
        )

    response = alice.delete("/api/code/validation/delete-me", headers=HEADERS)
    assert response.status_code == 204
    assert alice.get("/api/code/validation/delete-me").status_code == 404
    with Database(settings.database_path).connect() as db:
        assert db.execute(
            "SELECT 1 FROM code_validations WHERE id = ?", ("delete-me",)
        ).fetchone() is None
        event = db.execute(
            "SELECT action, target_id FROM audit_events WHERE action = ? ORDER BY id DESC LIMIT 1",
            ("code.validation.delete",),
        ).fetchone()
    assert event["target_id"] == "delete-me"


def test_active_validation_cannot_be_deleted(
    session: Callable[..., TestClient], settings: Settings
) -> None:
    alice = session("alice@example.com")
    with Database(settings.database_path).connect() as db:
        user_id = db.execute(
            "SELECT id FROM users WHERE email = ?", ("alice@example.com",)
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO code_validations (id, user_id, status) VALUES (?, ?, 'running')",
            ("still-running", user_id),
        )

    response = alice.delete("/api/code/validation/still-running", headers=HEADERS)
    assert response.status_code == 409
    with Database(settings.database_path).connect() as db:
        assert db.execute(
            "SELECT status FROM code_validations WHERE id = ?", ("still-running",)
        ).fetchone()["status"] == "running"
