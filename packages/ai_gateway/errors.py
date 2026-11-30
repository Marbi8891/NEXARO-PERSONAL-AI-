"""Errores del AI Gateway y su traducción a una respuesta para el usuario.

Los mensajes de `ProviderError` NO se muestran al usuario: pueden llevar URLs internas o texto del
proveedor. Lo que ve el usuario sale de `describe_error`, que distingue la causa (modelo no
descargado, timeout, memoria, proveedor caído...) sin exponer detalles internos. El detalle
técnico se registra en los logs del gateway.
"""

from dataclasses import dataclass


class ProviderError(Exception):
    """Fallo al consultar un proveedor de IA. El mensaje no debe exponerse al cliente."""


class ProviderTimeoutError(ProviderError):
    pass


class ProviderUnavailableError(ProviderError):
    pass


class ProviderResourceError(ProviderError):
    """El proveedor no tiene memoria u otros recursos para cargar o ejecutar el modelo."""


class ProviderHTTPError(ProviderError):
    """El proveedor respondió con un estado HTTP de error. `detail`: su mensaje (solo para logs)."""

    def __init__(self, message: str, *, status: int, detail: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.detail = detail


class PolicyError(Exception):
    """La política del gateway rechaza la solicitud (no es un fallo del proveedor)."""


class ModelNotAvailableError(PolicyError):
    """El modelo elegido no está disponible. El mensaje es apto para el usuario."""


@dataclass(frozen=True)
class ErrorInfo:
    status: int  # código HTTP de la respuesta
    code: str  # identificador estable para la interfaz
    message: str  # apto para el usuario


TIMEOUT_MESSAGE = (
    "El modelo ha tardado demasiado en responder. Los modelos grandes sin GPU pueden necesitar "
    "varios minutos: prueba con un modelo más pequeño o aumenta AI_TIMEOUT_SECONDS."
)


def describe_error(exc: Exception) -> ErrorInfo:
    """Causa de un error de IA para la respuesta HTTP o el evento de error del streaming."""
    if isinstance(exc, ModelNotAvailableError):
        return ErrorInfo(422, "model_not_available", str(exc))
    if isinstance(exc, PolicyError):
        return ErrorInfo(422, "policy_rejected", str(exc))
    if isinstance(exc, ProviderTimeoutError):
        return ErrorInfo(504, "model_timeout", TIMEOUT_MESSAGE)
    if isinstance(exc, ProviderResourceError):
        return ErrorInfo(
            503,
            "model_out_of_memory",
            "El equipo no tiene memoria suficiente para este modelo. Elige un modelo más pequeño.",
        )
    if isinstance(exc, ProviderUnavailableError):
        return ErrorInfo(
            503,
            "provider_unavailable",
            "No se puede conectar con el servicio de modelos (Ollama). "
            "Comprueba que está en marcha.",
        )
    if isinstance(exc, ProviderHTTPError):
        return ErrorInfo(
            502, "provider_error", f"El servicio de modelos devolvió un error ({exc.status})."
        )
    if isinstance(exc, ProviderError):
        return ErrorInfo(502, "provider_error", "Respuesta no válida del servicio de modelos.")
    return ErrorInfo(500, "internal_error", "Error interno al consultar la IA.")
