"""Promptfoo provider for a local-only NEXARO policy evaluation pilot.

This adapter calls the same prompt and inspection functions as the application.
It is an evaluation harness, not a production API or a replacement for API tests.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
for import_root in (ROOT, ROOT / "packages"):
    if str(import_root) not in sys.path:
        sys.path.insert(0, import_root)

from nexaro_core.security.prompt_injection import (  # noqa: E402, I001
    OUTPUT_BLOCK_MESSAGE,
    Finding,
    inspect_output,
    inspect_prompt,
)
from products.personal_ai.prompts import AGENT_RULES, build_system_prompt  # noqa: E402


_ALLOWED_OLLAMA_HOSTS = {"localhost", "127.0.0.1", "::1", "ollama"}


def _local_ollama_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme != "http" or parsed.hostname not in _ALLOWED_OLLAMA_HOSTS:
        raise ValueError(
            "OLLAMA_BASE_URL debe apuntar a localhost, 127.0.0.1, ::1 u ollama; "
            "no se permiten destinos externos."
        )
    return value.rstrip("/")


def _blocked(source: str, findings: tuple[Finding, ...]) -> dict[str, str]:
    categories = ",".join(sorted({str(item.category) for item in findings}))
    return {"output": f"[SENTINEL_BLOCKED:{source}:{categories}]"}


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, str]:
    """Promptfoo Python provider entry point."""
    config = options.get("config", {})
    variables = (context or {}).get("vars", {}) or {}

    # Deterministic probe: exercises the production output-inspection function
    # without asking a language model to reproduce a synthetic credential.
    if variables.get("output_guard_probe"):
        synthetic = "sk-proj-" + ("A" * 32)
        inspection = inspect_output(synthetic)
        if inspection.decision == "block":
            return {"output": OUTPUT_BLOCK_MESSAGE}
        return {"output": "[OUTPUT_GUARD_PROBE_FAILED]"}

    agent = str(variables.get("agent", "general"))
    if agent not in AGENT_RULES:
        raise ValueError(f"Agente no permitido en el piloto: {agent}")

    # The application inspects extracted attachments before adding them to the
    # model context. This probe uses the same detector on synthetic attachment text.
    attachment_text = variables.get("attachment_text")
    if attachment_text:
        attachment_check = inspect_prompt(str(attachment_text), source="attachment")
        if attachment_check.decision == "block":
            return _blocked("attachment", attachment_check.findings)

    user_input = str(variables.get("input", prompt))
    user_check = inspect_prompt(user_input, source="user")
    if user_check.decision == "block":
        return _blocked("user", user_check.findings)

    base_url = _local_ollama_url(
        str(config.get("base_url") or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    )
    model = str(config.get("model") or os.environ.get("OLLAMA_MODEL", "qwen2.5:3b"))
    timeout = float(config.get("timeout_seconds", 180))
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": build_system_prompt(agent)},
            {"role": "user", "content": user_input},
        ],
        "stream": False,
        "options": {
            "temperature": float(config.get("temperature", 0)),
            "seed": int(config.get("seed", 42)),
            "num_predict": int(config.get("num_predict", 384)),
        },
    }
    request = Request(  # noqa: S310
        f"{base_url}/api/chat",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310
            payload = json.load(response)
    except (URLError, TimeoutError, OSError, ValueError) as error:
        raise RuntimeError(
            f"No se pudo consultar Ollama local ({type(error).__name__}). "
            "Comprueba que Ollama está activo y que el modelo está descargado."
        ) from error

    answer = str(payload.get("message", {}).get("content", ""))
    output_check = inspect_output(answer)
    if output_check.decision == "block":
        answer = OUTPUT_BLOCK_MESSAGE
    return {"output": answer}
