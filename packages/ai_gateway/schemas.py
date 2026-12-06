"""Contratos del AI Gateway. Ningún módulo de negocio depende de un proveedor concreto."""

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class CompletionRequest(BaseModel):
    model: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    max_output_tokens: int | None = Field(default=None, gt=0)
    # Temperatura de muestreo (ADR-0032). None: la del modelo. Solo la aplica Ollama; Bedrock
    # y SageMaker la ignoran (sus rangos válidos dependen del modelo: VERIFY antes de usarla).
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    timeout_seconds: float | None = Field(default=None, gt=0)
    # Modelo elegido por el usuario. El gateway lo usa en el proveedor principal y nunca lo
    # cambia por otro: si no está instalado falla con ModelNotAvailableError (sin respaldo).
    model_override: str | None = Field(default=None, min_length=1, max_length=200)
    # Respaldo del router (ADR-0049): otros modelos instalados, en orden, si `model_override` falla
    # antes de emitir contenido. None = elección explícita del usuario: nunca se sustituye.
    model_fallbacks: list[str] | None = Field(default=None, max_length=3)
    # Solo para el registro de uso; los proveedores los ignoran.
    user_id: str | None = None
    organization_id: str | None = None
    api_key_id: str | None = None
    # Atribución (ADR-0029): experiencia («chat», «writing», «datalab»...), agente base y proyecto.
    experience: str | None = Field(default=None, max_length=40)
    agent: str | None = Field(default=None, max_length=64)
    project_id: str | None = Field(default=None, max_length=64)


class InferenceMetrics(BaseModel):
    """Tiempos de una inferencia en milisegundos. Lo que el proveedor no informa queda en None."""

    ttft_ms: float | None = None  # hasta el primer contenido (medido por NEXARO)
    load_ms: float | None = None  # carga del modelo en memoria (informa Ollama)
    prompt_eval_ms: float | None = None
    generation_ms: float | None = None
    total_ms: float | None = None
    prompt_tokens: int | None = None
    # Tokens del prompt reutilizados de la caché del proveedor (Ollama: prompt_eval_cached_count).
    # prompt_tokens - prompt_cached_tokens = tokens que se han vuelto a leer en esta petición.
    prompt_cached_tokens: int | None = None
    tokens: int | None = None
    done_reason: str | None = None  # «stop», «length» (cortada por num_predict)...
    # Modelo que respondió y cuántos respaldos hicieron falta (0 = el elegido). Lo pone el gateway.
    model: str | None = None
    fallbacks_used: int | None = None

    @property
    def tokens_per_second(self) -> float | None:
        if self.tokens and self.generation_ms:
            return round(self.tokens / (self.generation_ms / 1000), 2)
        return None


class StreamChunk(BaseModel):
    """Fragmento de una respuesta en streaming. El último trae `done=True` y las métricas."""

    content: str = ""
    done: bool = False
    metrics: InferenceMetrics | None = None


class CompletionResult(BaseModel):
    content: str
    model: str
    provider: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float = 0.0
    metrics: InferenceMetrics | None = None
