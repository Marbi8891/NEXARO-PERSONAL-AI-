# Code Validation & Self-Correction Engine — Fase 1: auditoría

- **Fecha:** 2026-11-30
- **Base auditada:** `main` @ `efe7cf9` (Merge PR #49 `security/hardening`)
- **Rama:** `feature/code-validation-self-correction`
- **Alcance:** solo lectura. No se ha modificado código.

## 0. Evidencia de partida (ejecutada, no supuesta)

| Comprobación | Resultado |
|---|---|
| `pytest` (Python 3.13, entorno de la sesión; el contenedor usa 3.12) | **1112 passed, 21 skipped**, 0 fallos, 148 s |
| Skips relevantes | 4 de `test_quality_eval.py` (no hay Docker en este entorno), 1 Postgres (`pgserver` no instalable aquí), 1 Terraform |
| `ruff check .` | Sin errores |
| `mypy` | **No ejecutado** en esta fase (VERIFY en Fase 2) |
| Prueba del router con mensajes de seguimiento | Ver §3.1: reproduce el cambio de modelo |

## 1. Arquitectura actual (lo que importa para este módulo)

```text
frontend (ES Modules) ──► apps/api/nexaro_api (FastAPI, routers, deps, rate limit)
                               │
                               ▼
               products/personal_ai/service.py  (chat, stream, historial, guard)
                               │  _resolve_model() → ai_gateway.router.select_model()
                               ▼
               packages/ai_gateway (gateway, policy, breaker, usage, providers/ollama)
                               │
                               ▼
                        Ollama local (qwen2.5:3b por defecto, num_ctx 4096)
```

Reglas de dependencia **comprobadas por test** (`tests/unit/test_architecture.py`, ADR-0001):

- `packages/*` no importa `products` ni `nexaro_api`.
- Un producto no importa otro producto ni `nexaro_api`.
- Dominio (`nexaro_core`, `products`) no importa FastAPI.

Consecuencia directa: el motor de validación **no puede vivir dentro de `products/personal_ai`**
si después lo van a usar la Fábrica (fase 3) o Learning. Va en `packages/code_validation/`.

## 2. Componentes reutilizables (no duplicar)

| Necesidad del spec | Ya existe | Dónde | Uso |
|---|---|---|---|
| Sandbox Docker endurecido | **Sí** (`--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges`, uid 65534, memoria/CPU/pids, `--ipc none`, tmpfs `noexec`, `timeout -k`, `docker rm -f` en `finally`, códigos 124/125/137) | `scripts/quality_eval.py` → `sandbox_command`, `run_python` | Extraer a `packages/code_validation/sandbox.py`; `quality_eval` pasa a importarlo |
| Extraer bloques de código de una respuesta | Sí (`_FENCE`, `python_code`) | `scripts/quality_eval.py` | Base del parser de outputs |
| Detección de respuesta truncada | Sí: `done_reason == "length"` → evento `done.truncated` | `ai_gateway` + `service._events` + `chat.js` | Señal dura para el Completeness Validator |
| Selección de modelo coder | Sí: `DEFAULT_PREFERENCES["coding"] = qwen2.5-coder, deepseek-coder, codellama` + `NEXARO_ROUTER_MODEL_CODING` | `packages/ai_gateway/router.py` | Reutilizar; corregir la continuidad (§3.1) |
| Registro de modelo usado por llamada | Sí: `model_usage` con experiencia/agente/proyecto (ADR-0029) | `ai_gateway/usage.py` | Atribuir con `experience="code_validation"`; no tabla paralela de uso |
| Rate limit + concurrencia | Sí: `acquire_generation` (429/503), `ConcurrencyGuard` | `apps/api/nexaro_api/deps.py` | Cada intento de corrección consume un hueco de generación |
| Origen/CSRF, auth, aislamiento | Sí, con tests de seguridad por módulo | `deps.py`, `tests/security/*` | Mismo patrón + `test_code_validation_isolation.py` |
| Métricas | Sí, **en memoria** (sin Prometheus), panel Operaciones | `nexaro_core/observability/metrics.py` | Contadores nuevos ahí; no introducir Prometheus |
| `request_id` | Sí | `nexaro_api/request_context.py` | Trazar cada validación |
| Auditoría | Sí: `audit_events` | `nexaro_core/audit` | `code.validation.run`, `code.sandbox.run` |
| Evaluación con casos reales | Sí: 42 casos, 4 con `python_tests` ejecutables | `scripts/eval/cases.json` | Medir la ganancia real de la autocorrección (antes/después) |
| Configuración centralizada | Sí: `Settings` + `compose.yaml` + `test_compose_stack.py` verifica que los defaults coinciden | `nexaro_core/config/settings.py` | Añadir los flags con el mismo contrato |

**No existe** ninguna ejecución de código en el backend (`grep subprocess|docker` en
`apps/ products/ packages/`: cero). La superficie de ejecución hoy es **cero**, y
`docs/APEX/MASTER_ROADMAP.md` tiene el sandbox (A9) como **Blocked: NEEDS_HUMAN**. Este módulo
es la primera pieza de A9: requiere esa decisión (§5).

## 3. Problemas detectados en el código real

### 3.1 Cambio de modelo entre turnos (causa raíz confirmada)

`_save_answer` guarda en la conversación el valor del selector (`"router"`), no la tarea ni el
modelo elegido. En cada turno, `_resolve_model` vuelve a clasificar **solo el mensaje nuevo**:

| Mensaje | Tarea clasificada |
|---|---|
| «Crea una función validar_email en Python con tests pytest» | `coding` |
| «No funciona, me da NameError: name re is not defined. Corrígelo» | **`general`** |
| «Los tests fallan, arréglalo» | **`general`** |
| «Ahora añade 3 casos más» | **`general`** |

Resultado: la corrección la hace `qwen2.5` (general) en vez de `qwen2.5-coder`. Es exactamente
el fallo de §1 «Routing» del encargo. Arreglo mínimo: guardar la última tarea enrutada en la
conversación y mantenerla en mensajes sin señal fuerte de otra tarea. Independiente del resto
y de bajo riesgo: **candidato a ir primero**.

### 3.2 Presupuesto de contexto

`OLLAMA_NUM_CTX=4096`, `OUTPUT_TOKENS_CODE=2048`. Un prompt de corrección lleva: sistema +
petición original + código + tests + errores estructurados + checklist. Con 2048 reservados a la
salida quedan ~2000 tokens de entrada: un par de archivos medianos ya no caben y el modelo
corregiría sobre texto recortado. Mitigación: corrección **por archivo** (solo los que fallan),
errores compactos y medir el tamaño antes de enviar (si no cabe → `FAILED` honesto, no
corrección a ciegas).

### 3.3 Coste temporal en CPU

Despliegue objetivo: ThinkPad, solo CPU. Una generación de código con un 3B tarda del orden de
minutos (`AI_TIMEOUT_SECONDS=180`). 1 generación + 2 correcciones + 3 ejecuciones en sandbox
puede pasar de **5-10 min**. Consecuencias de diseño:

- La validación **no puede ser síncrona** dentro de `POST /api/chat`: debe ser un trabajo con
  estado consultable (`GET /api/code/validation/{id}`) o eventos en el stream.
- Debe ser **opt-in** (botón «Validar código» / agente Desarrollador), no en cada mensaje.
- Cada intento ocupa uno de los `CHAT_MAX_CONCURRENT=2` huecos: una validación larga puede
  bloquear el chat del usuario. VERIFY con medición real en el ThinkPad.

### 3.4 Imagen del sandbox

`python:3.12-slim` **no trae pytest**. Hace falta una imagen propia y controlada
(`nexaro-sandbox-python`: base fijada por digest + `pytest` y `ruff` fijados por versión,
construida localmente, `--pull never`). Ruff analiza sin ejecutar, pero el código sigue siendo
no fiable: se ejecuta también dentro del sandbox, no en el backend.

### 3.5 Bind mount desde dentro de un contenedor

`run_python` monta un `TemporaryDirectory` del anfitrión. Si quien lanza `docker run` está
dentro de un contenedor, la ruta la resuelve el **daemon** en el anfitrión y no existe. Hay que
pasar los archivos por `docker cp`/stdin (tar), no por bind mount.

## 4. Contradicciones e imprecisiones del encargo

| # | Encargo | Problema | Propuesta |
|---|---|---|---|
| C1 | «Máximo de 3 intentos» vs `NEXARO_CODE_MAX_RETRIES=2` | Ambiguo | **ASSUMPTION:** 1 generación + 2 correcciones = 3 intentos. `MAX_RETRIES` cuenta correcciones |
| C2 | «Sin acceso al Docker socket» + «contenedor destruido tras cada ejecución» | Para crear contenedores **alguien** necesita el socket. Si es el backend, el backend pasa a ser root del anfitrión | Decisión §5 (NEEDS_HUMAN) |
| C3 | Métricas con nombres Prometheus (`_total`, `_seconds`) | El proyecto no usa Prometheus (métricas en memoria, decisión previa) | Mismos nombres como contadores en `metrics.py`; sin dependencia nueva |
| C4 | Bandit, Pyright/mypy en el sandbox | Más imagen, más tiempo por intento, poco valor en snippets de chat | v1: `ast` + Ruff (reglas F, E9, B, S seleccionadas). mypy/Bandit: no en v1 |
| C5 | Requirement Compliance «convertir la solicitud en requisitos» | Con un 3B, extraer requisitos con IA y marcarlos PASS sería la IA validándose a sí misma | Extracción **determinista** de patrones conocidos (pytest, «al menos N», nombre de función, «sin librerías externas», archivos pedidos). Lo no reconocido queda `UNVERIFIED`, nunca `PASS` |
| C6 | Autocorrección en todo el chat | El agente **Tutor** no debe entregar soluciones (ADR-0020) | Desactivada para `tutor`; solo validación sin corrección |
| C7 | Fase 6 «Frontend» con 8 estados en vivo | Requiere eventos nuevos en el stream | Eventos aditivos `validation` en el SSE existente (mismo patrón que `routing`) |
| C8 | Endpoints `/api/code/*` y «sin duplicar» | Correcto; no existe nada equivalente | Router nuevo `apps/api/nexaro_api/routers/code_validation.py` |

## 5. Decisión: quién lanza el sandbox

> **Decidido por el propietario (2026-11-30): opción B** (ADR-0041). Fases 1.5 y 2 aprobadas y
> en marcha sin esperar a la Fase 3.

Impacto alto (seguridad del anfitrión, irreversible en la práctica una vez desplegado).

| Opción | Cómo | Pros | Contras |
|---|---|---|---|
| **A. Socket en el backend** | Montar `/var/run/docker.sock` en `nexaro-backend` | Lo más simple | Backend expuesto a Internet vía Tailscale = **root del anfitrión** si se compromete. Rompe el endurecimiento de ADR-0040. **Descartada** |
| **B. Servicio `nexaro-runner`** | Contenedor nuevo, mínimo, **sin puertos publicados**, en red interna solo con el backend; único que habla con Docker, a través de `docker-socket-proxy` restringido a contenedores. Cada ejecución = contenedor efímero con los flags de `quality_eval` | Contenedor nuevo y destruido por ejecución (lo pide el encargo); el backend sigue sin socket; superficie del runner: una API de 2 rutas con entrada validada | Un servicio y una imagen más; el runner sigue siendo sensible (si se compromete, controla Docker). Docker Desktop en Windows: VERIFY ruta del socket |
| **C. Runner sin Docker** | Contenedor endurecido que ejecuta cada trabajo como subproceso con `setrlimit` + timeout + directorio temporal, sin red, intercambio por volumen | Sin socket en ningún sitio | Aislamiento entre trabajos débil (mismo uid y kernel namespace del runner); no cumple «entorno destruido por ejecución» |

**Recomendación: B.** Es la única que cumple a la vez «nunca en el host», «contenedor destruido»
y «backend sin socket». Mientras no se decida, las fases 2 (validación estática, sin ejecutar) y
el arreglo del router (§3.1) se pueden hacer sin riesgo, y el resultado se reporta como
`NOT EXECUTED` / `PARTIALLY VERIFIED` con honestidad.

## 6. Diseño propuesto (encaja con lo existente)

```text
packages/code_validation/          # puro: sin FastAPI, sin products (test_architecture lo exige)
  __init__.py
  schemas.py        # ValidationReport, Attempt, Issue, Requirement (Pydantic)
  parser.py         # respuesta del modelo → archivos {path, content}; reutiliza _FENCE
  completeness.py   # truncado (done_reason), fences abiertos, placeholders, archivos ausentes
  python_static.py  # ast.parse, imports (sys.stdlib_module_names + permitidos), regex re.compile
  tests_check.py    # pytest vs unittest por AST, nº de casos (parametrize cuenta), asserts
  requirements.py   # checklist determinista; PASS solo con evidencia
  claims.py         # afirmaciones del modelo («todos los tests pasan») sin logs → FAILED
  sandbox.py        # cliente del runner (B); extraído de scripts/quality_eval.py
  loop.py           # generar → validar → corregir; generador inyectado (gateway), tope C1
  report.py         # VERIFIED / PARTIALLY VERIFIED / NOT EXECUTED / FAILED
apps/runner/        # solo si se aprueba B
apps/api/nexaro_api/routers/code_validation.py   # POST /api/code/validate, GET /{id}, GET /{id}/logs
packages/nexaro_core/database/migrations/{sqlite,postgresql}/0023_code_validation.sql
docs/decisions/0041-code-validation-engine.md
```

Detección de «tests eliminados para pasar» (caso 20): el nº de tests y de asserts del intento
*n+1* no puede bajar respecto al intento *n* salvo que el error fuera precisamente un test
inválido; si baja → `FAILED`, no `VERIFIED`.

## 7. Archivos que se modificarían

| Archivo | Cambio |
|---|---|
| `packages/ai_gateway/router.py` | Continuidad de tarea (parámetro `previous_task`) |
| `products/personal_ai/service.py` | Guardar/leer la tarea enrutada; disparar validación opt-in |
| `packages/nexaro_core/database/migrations/*/0023_*.sql` | `conversations.routed_task`; tablas `code_validations`, `code_validation_attempts` (cascada con usuario/conversación) |
| `packages/nexaro_core/config/settings.py`, `.env.example`, `compose.yaml` | Flags `NEXARO_CODE_*` |
| `tests/unit/test_compose_stack.py`, `test_settings.py` | Paridad de defaults Settings ↔ Compose |
| `packages/nexaro_core/observability/metrics.py` | Contadores de validación |
| `apps/api/nexaro_api/main.py` | Registrar router |
| `frontend/js/views/chat.js` (+ componente) | Panel de validación con eventos `validation` |
| `scripts/quality_eval.py` | Importar el sandbox común (sin duplicar) |
| `compose.yaml`, `apps/runner/`, `infrastructure/sandbox/Dockerfile` | Solo con la opción B |
| `docs/APEX/MASTER_ROADMAP.md` | A9 parcialmente desbloqueado |

## 8. Riesgos

| Riesgo | Prob. | Impacto | Mitigación |
|---|---|---|---|
| Escape del sandbox | Baja | Crítico | Flags de `quality_eval` + imagen mínima + runner sin red externa + tests de seguridad (red, fs, procesos, fork bomb, memoria) |
| Corrección sobre contexto recortado (§3.2) | Alta | Medio | Corrección por archivo; medir antes de enviar |
| Latencia en CPU (§3.3) | Alta | Medio | Opt-in, trabajo asíncrono, tope de intentos, medición real |
| Falsos `VERIFIED` | Media | Alto | `VERIFIED` solo con exit code 0 del sandbox + nº de tests ≥ requerido + sin bajada de tests |
| Regex catastrófica (ReDoS) en el validador | Media | Medio | Las regex del usuario se prueban **en el sandbox**, nunca en el backend; en backend solo `re.compile` |
| Regresión del chat | Baja | Alto | Todo detrás de `NEXARO_CODE_VALIDATION_ENABLED`; los 1112 tests como línea base |

## 9. Plan por fases (ajustado al código real)

| Fase | Contenido | Depende de | Ejecuta código no fiable |
|---|---|---|---|
| 1 | Esta auditoría | — | No |
| 1.5 | Continuidad del router (§3.1) + tests | — | No |
| 2 | `packages/code_validation`: parser, completeness, python_static, tests_check, requirements, claims, report + tests unitarios (casos 1-7, 14, 15, 18, 19) | — | No |
| 3 | Imagen sandbox + runner (opción B) + pytest runner + tests de seguridad (8-10, 16, 17) | **Decisión §5** | Sí |
| 4 | Loop de autocorrección + historial + migración (11-13, 20) | 2, 3 | Sí |
| 5 | Integración router/telemetría/API | 1.5, 4 | — |
| 6 | Frontend | 5 | — |
| 7 | Revisión de seguridad (Docker, socket proxy, secrets, red, rate limit) | 3-6 | — |
| 8 | CI, build, Docker, regresión + medición con `scripts/eval` antes/después | todas | — |

## 10. Dependencias nuevas previstas

- **Backend:** ninguna (todo con `ast`, `re` y `sys.stdlib_module_names`; el backend no lanza procesos: el
  backend habla HTTP con el runner usando `httpx`, ya presente).
- **Imagen sandbox:** `pytest` y `ruff`, versiones fijadas.
- **Runner (opción B):** `docker-socket-proxy` (imagen fijada por digest). VERIFY alternativa:
  CLI `docker` en el runner con el socket directo, si el proxy no compensa.
