# Auditoría previa: integración de Colibrì como proveedor de inferencia

- **Fecha:** 2026-12-14
- **Rama:** `feat/colibri-inference-provider` (creada desde `main` @ `1252d3b`, merge de la PR #186)
- **Alcance:** solo lectura del código de NEXARO y de la versión publicada de Colibrì antes de
  escribir código. Este documento recoge lo encontrado; las decisiones están en
  [ADR-0061](../decisions/0061-colibri-inference-provider.md).

## 1. Estado inicial del repositorio

| Comprobación | Resultado |
|---|---|
| Cambios locales | Ninguno (clon limpio de `main`) |
| Rama `feat/colibri-inference-provider` en remoto | No existía |
| PR abiertas que tocan `packages/ai_gateway/` | #79, #112, #116, #118, #122 (router Rust/Python), #128 (ADR de failover), #160 (AI Council), #183/#185/#187 (cortacircuitos). Ninguna toca `providers/`, `apps/api/nexaro_api/gateway.py` ni `KNOWN_PROVIDERS` |
| Último ADR numerado en `main` | 0060 → se usa **0061** (ADR-EAP-003: el número definitivo se fija al fusionar) |

Riesgo de conflicto: bajo. Las PR del cortacircuitos tocan `breaker.py`/`rust_breaker.py`; esta
integración no los modifica.

## 2. Arquitectura encontrada (código real)

```
products/* ──► ctx.provider (Gateway, contrato ChatProvider)
                 │  _routes_for(): sin modelo elegido → rutas configuradas (AI_PROVIDER_ORDER)
                 │                 con modelo elegido / router → SOLO el proveedor principal
                 ├─ CircuitBreaker por proveedor + por modelo (ADR-0049)
                 ├─ reintento solo ante ProviderUnavailableError
                 ├─ presupuesto y nube (CLOUD_PROVIDERS, AI_ALLOW_CLOUD)
                 └─ UsageStore.record() + log por intento (sin prompt)
apps/api/nexaro_api/gateway.py::build_gateway()  ◄── único punto de registro de proveedores
packages/nexaro_core/config/settings.py          ◄── KNOWN_PROVIDERS, CLOUD_PROVIDERS, validación
```

### Puntos de extensión localizados

| Punto | Archivo | Qué hay que tocar |
|---|---|---|
| Registro de proveedores | `apps/api/nexaro_api/gateway.py` (`build_gateway`, cadena `if/elif` por nombre) | Una rama `elif name == "colibri"` |
| Lista de proveedores válidos | `packages/nexaro_core/config/settings.py` (`KNOWN_PROVIDERS`) | Añadir `colibri`; **no** a `CLOUD_PROVIDERS` |
| Contrato | `packages/ai_gateway/providers/base.py` (`ChatProvider`, `StreamingChatProvider`) | Ninguno: se implementa tal cual |
| Capacidades opcionales (duck typing) | `gateway.py`: `list_models`, `show_model`, `loaded_models`, `pull_model`, `delete_model`, `embed`, `aclose` | Implementar las tres primeras y `aclose`; **no** las de gestión |
| Inventario / router | `model_catalog.py::ModelInventory` lee `available_models`, `loaded_models`, `model_details` del Gateway | Ninguno: llegan desde el proveedor |
| Registro de modelos (APEX A3) | `apps/api/nexaro_api/model_registry.py` usa `describe()` (todas las rutas) | Ninguno |

### Contratos existentes que condicionan el diseño

1. **`ChatProvider`**: `name`, `complete()`, `health()`; `stream()` opcional.
2. **Errores**: `ProviderUnavailableError` (cuenta en el cortacircuitos y se reintenta),
   `ProviderTimeoutError` (no se reintenta), `ProviderHTTPError(status, detail)`,
   `ProviderResourceError`, `ModelNotAvailableError` (mensaje apto para el usuario). Los
   mensajes de `ProviderError` no se muestran al usuario.
3. **Selección de modelo**: `model_override` y el respaldo del router (`model_fallbacks`) solo
   consultan el **proveedor principal** (el primero de `AI_PROVIDER_ORDER`). Los nombres de
   modelo no llevan proveedor. Es la diferencia más importante entre la documentación pedida
   («el router puede seleccionar modelos de Colibrì») y el código: hoy el router solo puede
   elegir entre los modelos del proveedor principal.
4. **Nombres canónicos**: `_canonical_model`/`model_key` añaden `:latest` a nombres sin `:`
   (convención de Ollama). Se aplica a ambos lados de cada comparación, así que un id de
   Colibrì como `glm-5.2-colibri` se compara de forma coherente.
5. **Métricas**: `InferenceMetrics`; lo que el proveedor no informa va como `None`.
   `tokens_per_second` necesita `tokens` y `generation_ms`.

### Diferencias entre documentación y código

| Documento | Dice | Código real |
|---|---|---|
| Petición de integración | `COLIBRI_BASE_URL=http://127.0.0.1:8080` | `coli serve` escucha por defecto en **8000** (docs/api.md de Colibrì) |
| Petición de integración | `COLIBRI_TIMEOUT_SECONDS` propio | El Gateway fija `timeout_seconds` en cada petición desde `AI_TIMEOUT_SECONDS`: un timeout por proveedor duplicaría la política |
| `compose.yaml` | — | `AI_PROVIDER_ORDER` **no se pasa al contenedor**: en Docker el backend siempre usa `ollama` aunque el `.env` diga otra cosa |
| `/api/health` | Respuesta `"ollama": "connected"` | Es un literal; con otro proveedor principal seguiría diciendo `ollama` (contrato público: no se cambia aquí) |
| `errors.describe_error` | — | El mensaje de proveedor caído nombra a Ollama de forma fija |
| `model_details` / `loaded_models` del Gateway | — | Solo consultan el proveedor principal; `describe()` sí recorre todas las rutas |

## 3. Colibrì: versión e implementación verificadas

- **Proyecto:** `JustVugg/colibri` (motor de inferencia en C, Apache-2.0), versión **2.4.0**
  (CHANGELOG, 2026-12-06), commit `3f367b9` revisado.
- **Servidor:** `coli serve` → `c/openai_server.py` (solo biblioteca estándar de Python).
  **Un modelo por proceso**, `--model-id` define el id; atiende una generación por ranura KV y
  encola el resto (FIFO, `--max-queue` 8, `--queue-timeout` 300 s).

Comprobado leyendo el código **y** ejecutando ese mismo servidor (`APIServer`) con un motor falso
(sin pesos de modelo) en este entorno:

| Aspecto | Resultado verificado |
|---|---|
| `GET /health` | 200 `{"status":"ok", ...}`; 503 `{"status":"restarting"|"engine_down"}` con `Retry-After` mientras el motor se reinicia. Sin clave: solo `status` si hay `COLI_API_KEY` y no se envía |
| `GET /v1/models` | `{"object":"list","data":[{"id","object":"model","owned_by":"colibri","capabilities":["chat",...], "context_length"?}]}`. `context_length` solo cuando el motor conoce su contexto |
| `POST /v1/chat/completions` | Respuesta OpenAI (`choices[0].message.content`, `finish_reason`, `usage`) |
| Streaming | SSE real: `data: {chat.completion.chunk}`; primer chunk con `role`, deltas `content`, razonamiento aparte en `delta.reasoning_content`, chunk final con `finish_reason`, `usage` solo con `stream_options.include_usage`, cierre `data: [DONE]`; keepalives como delta vacío o comentario SSE |
| Errores | JSON `{"error":{"message","type","param","code"}}`. Modelo distinto del servido → **404 `model_not_found`**; cola llena/agotada → **429** `queue_full`/`queue_timeout`; motor caído en curso → `engine_error`; contexto excedido → 400 `context_length_exceeded` |
| Error tras empezar el stream | El servidor deja de escribir y cierra: no hay status nuevo. Debe tratarse como respuesta incompleta |
| Cancelación | Detecta la desconexión del cliente y cancela la generación (`cancelled_total`) |
| Parámetros | `max_tokens`, `temperature`, `top_p`, `stop` (≤4), `stream`, `stream_options` aceptados. Penalizaciones, `logit_bias`, imágenes en motores de texto: **400 explícito** |
| Tool calling | Depende del motor (GLM, DeepSeek V4, Kimi, Qwen sí; Inkling, OLMoE no). **No se usa**: `CompletionRequest` no tiene herramientas |
| Autenticación | Opcional: `Authorization: Bearer` cuando el servidor tiene `COLI_API_KEY` |
| Gestión de modelos | No hay API de descarga/borrado en el servidor (la hace el instalador `coli`). Coherente con «no descargar modelos automáticamente» |
| Docker | `docker/Dockerfile` clona GitHub **dentro** de la imagen en cada build; no hay imagen publicada ni fijada por digest |

**No verificado** (sin hardware ni pesos en este entorno): inferencia real, rendimiento, valores
reales de `context_length`, comportamiento con memoria insuficiente.

## 4. Riesgos

| Riesgo | Impacto | Mitigación prevista |
|---|---|---|
| URL remota en `COLIBRI_BASE_URL` → prompts fuera de la máquina | Alto | Validación en `Settings`: solo loopback, IP privadas, `localhost`, nombres de un solo nivel (servicio Compose) o `*.internal`/`*.local`; sin credenciales en la URL; httpx no sigue redirecciones |
| Router solo ve el proveedor principal | Medio | Documentado; Colibrì participa en el router cuando es principal. Multi-proveedor = cambio de contrato, se propone en el ADR y no se implementa |
| Cola de Colibrì (429) abre el cortacircuitos | Medio | 429 se trata como indisponibilidad (reintento + cortacircuitos), igual que un proveedor saturado; documentado |
| Mensaje final `assistant` continúa el turno en Colibrì (no en Ollama) | Bajo | Ningún flujo de NEXARO termina en `assistant`; documentado |
| Prefill en frío de minutos | Medio | Reutiliza `AI_TIMEOUT_SECONDS`; documentar subirlo |
| `AI_PROVIDER_ORDER` no llega al contenedor | Medio | Pasarlo en `compose.yaml` con el mismo valor por defecto (`ollama`) |

## 5. Cambios mínimos necesarios

1. `packages/ai_gateway/providers/colibri/` con `ColibriProvider` (httpx, SSE).
2. `Settings`: `colibri` en `KNOWN_PROVIDERS`; `COLIBRI_ENABLED` (false), `COLIBRI_BASE_URL`,
   `COLIBRI_MODEL`, `COLIBRI_API_KEY` (opcional); validación de URL y doble activación.
3. `build_gateway`: una rama más.
4. `compose.yaml`: pasar `AI_PROVIDER_ORDER` y `COLIBRI_*` al backend (valores por defecto
   iguales a `Settings`).
5. Tests, documentación, ADR. **Sin** cambios en router, catálogo, reglas compartidas Python/Rust,
   cortacircuitos ni crates Rust.

## 6. Compatibilidad

- Con `AI_PROVIDER_ORDER=ollama` (por defecto) el código nuevo no se instancia: comportamiento
  idéntico al actual.
- AWS: `CLOUD_PROVIDERS` no cambia; Colibrì es local y no entra en presupuesto ni en la política de
  nube.
- Rust: no se toca `crates/` ni `router_rules.json`/fixtures compartidos.

No se ha encontrado una incompatibilidad que obligue a modificar contratos fundamentales para la
integración básica. La selección multi-proveedor sí lo exigiría y queda como propuesta.
