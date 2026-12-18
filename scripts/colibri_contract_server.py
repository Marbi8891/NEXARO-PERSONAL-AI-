"""Servidor HTTP REAL de Colibrì (`c/openai_server.py`) con un motor FALSO (pruebas de contrato).

No carga pesos ni ejecuta inferencia: valida que NEXARO habla bien con el gateway HTTP de Colibrì
(rutas, SSE, errores, autenticación, cancelación). No sustituye a una prueba con un modelo real.

    python3 -I scripts/colibri_contract_server.py /ruta/a/colibri/c [--api-key CLAVE]

Imprime en la primera línea `{"port": N, "model": "..."}` y sirve hasta que se le termina.
"""

import argparse
import json
import sys
import time
from typing import Any

MODEL_ID = "contract-colibri"
TOKENS = ("Hola", " desde", " Colibrì")


class FakeEngine:
    """Motor mínimo con la firma de `Engine.generate()` que usa el gateway de Colibrì 2.4.0."""

    supports_logprobs_echo = False
    supports_tok_ids = False

    def __init__(self, delay: float) -> None:
        self.delay = delay

    def generate(
        self,
        prompt: str,
        maximum: int,
        temperature: float,
        top_p: float,
        on_text: Any,
        cache_slot: int = 0,
        cancelled: Any = None,
        grammar: Any = None,
        stopped: Any = None,
        on_accept: Any = None,
        **_: Any,
    ) -> dict[str, Any]:
        if on_accept is not None:
            on_accept({"prompt_tokens": 7})
        emitted = 0
        tokens = TOKENS if "lento" not in prompt else TOKENS * 200
        for text in tokens:
            if cancelled is not None and cancelled():
                break
            on_text(text)
            emitted += 1
            if stopped is not None and stopped():
                break
            time.sleep(self.delay)
        return {"prompt_tokens": 7, "completion_tokens": emitted, "length_limited": False}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", help="carpeta c/ del repositorio de Colibrì")
    parser.add_argument("--api-key", default=None)
    parser.add_argument("--delay", type=float, default=0.02)
    args = parser.parse_args()
    sys.path.insert(0, args.source)
    from openai_server import APIServer  # código de Colibrì, de la ruta dada

    server = APIServer(
        ("127.0.0.1", 0), FakeEngine(args.delay), MODEL_ID, args.api_key, 64, kv_slots=1
    )
    print(json.dumps({"port": server.server_port, "model": MODEL_ID}), flush=True)
    server.serve_forever(0.01)


if __name__ == "__main__":
    main()
