# ADR-0039: Diagnóstico de los fallos de IA

- **Estado:** Aceptada
- **Fecha:** 2026-11-30
- **Relacionada:** ADR-0038 (ofertas desde su enlace), AI Gateway

## Contexto

Analizando una oferta de InfoJobs con `deepseek-r1:14b`, la interfaz mostró «Error al consultar el
servicio de IA». Reproducido con la aplicación y el gateway reales contra un Ollama simulado:
modelo no descargado (Ollama 404), falta de memoria (500 «model requires more system memory»),
tiempo agotado y Ollama caído daban **la misma respuesta 502 y ninguna línea de log**. Solo
`model_usage.error_kind` guardaba la clase del error, y 404 y 500 compartían `ProviderError`.
Además, `AI_TIMEOUT_SECONDS` del `.env` no llegaba al contenedor (Compose no pasa el `.env`
completo), así que el tiempo no se podía ampliar para un modelo grande en CPU.

## Opciones

- **A. Clasificar en el proveedor y traducir en un único punto** *(elegida)*: subclases de
  `ProviderError`, una función `describe_error` → (HTTP, código, mensaje) usada por todas las
  rutas y por el streaming, y un log por intento en el gateway.
- **B. Devolver el mensaje del proveedor al cliente:** filtraría URLs internas y textos de Ollama.
- **C. Un segundo gateway o un servicio de diagnóstico:** complejidad sin necesidad.

## Decisión

- Ollama: 404 → `ModelNotAvailableError` (422, mensaje con el nombre del modelo); textos de
  memoria/«killed» → `ProviderResourceError` (503); otros estados → `ProviderHTTPError` con el
  estado y el texto recortado a 300 caracteres **solo para el log**.
- Respuestas: `detail: {code, message}` en las rutas internas; texto en `/api/v1` (contrato
  público). Timeout 504, Ollama caído o sin memoria 503, otros 502.
- El gateway registra cada intento (`ai ok|error`, proveedor, modelo, causa, latencia, tiempo de
  carga). Nunca el prompt ni la respuesta.
- Reintentos: sin cambios (solo ante indisponibilidad, `AI_MAX_RETRIES`); un timeout no se repite.
- Compose pasa `AI_TIMEOUT_SECONDS`, `AI_MAX_RETRIES`, `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE` y
  `CAREER_*` desde el `.env`. No se usa `env_file` completo: activaría de golpe variables que hoy
  se ignoran (p. ej. `NEXARO_ENV`, nube) y eso es una decisión aparte (auditoría, BUG-2).
- Se elimina `<think>…</think>` en `complete()`: los modelos de razonamiento rompían los formatos
  por líneas. En streaming se deja (el chat lo muestra tal cual).
- El chat no descarga enlaces: el prompt lo dice y la interfaz ofrece llevar el enlace a Empleo,
  que ya tiene la descarga segura (ADR-0038). No hay un segundo lector de URL.

## Trade-offs y consecuencias

- Cambia el código HTTP de un timeout (502 → 504) y el cuerpo de error de las rutas internas.
- Las fases de espera de la interfaz son orientativas: el servidor no informa del progreso de
  carga del modelo.
- La detección de memoria depende del texto de Ollama; si cambia, cae en `provider_error` (502)
  y el texto exacto queda en el log.
