# NEXARO AI — Auditoría técnica integral

- **Fecha:** 2026-11-30
- **Fuente de verdad auditada:** `main` @ `4a58296` (merge del PR #46). El PR #47 (`feat/career-assistant`) se evalúa aparte.
- **Modo:** solo lectura. No se ha modificado código ni se han hecho commits, pushes o cambios de rama en el repositorio. La auditoría se ha hecho sobre una copia de trabajo aislada (worktree) de `main`.
- **Estados usados:** IMPLEMENTED · PARTIAL · IMPLEMENTED_UNVERIFIED · PLANNED · NOT_IMPLEMENTED · BROKEN.

---

## Executive Summary

NEXARO AI es un **monolito modular local-first bien construido**:

| Componente | Tecnología |
|---|---|
| Backend | FastAPI con `sqlite3` y migraciones versionadas |
| Frontend | HTML/CSS/ES Modules bajo CSP estricta |
| Modelos | Ollama, a través de un gateway con respaldo, cortacircuitos y política de nube |

La plataforma base (autenticación, organizaciones, auditoría, Docker, tests y CI de seguridad) tiene un **nivel alto y verificado**: 983 tests en verde, 94 % de cobertura de ramas, Bandit y pip-audit limpios, y un contenedor endurecido.

La parte de **IA es pragmática y más pequeña de lo que sugieren los nombres** de algunos documentos:

| Pieza | Qué es en realidad |
|---|---|
| Router | Clasificación de la tarea por reglas (regex) más preferencias de modelo |
| «Agentes» | Perfiles de prompt con una sola herramienta, la búsqueda en documentos, que ejecuta el backend |
| RAG | **Léxico** (BM25) con citas; no hay embeddings ni recuperación semántica |
| Consensus Engine y Balance Loader | **No existen en el código**, solo en `docs/APEX/` |

Hay **un problema real de configuración (Medium)**: en Docker, 40 de las 58 variables documentadas en `.env.example` no llegan al contenedor. `NEXARO_ENV=production` y los modelos del Router no tienen efecto.

**Nivel actual:** proyecto backend sólido de perfil junior avanzado o mid, con mentalidad de producción. Para perfiles de *AI Engineer* le faltan las tres piezas que un entrevistador va a buscar:
- recuperación semántica evaluada;
- uso real de herramientas por un modelo, con permisos y aprobación humana;
- un routing basado en métricas medidas.

---

## 1. Estado del repositorio

### Git Audit

| Elemento | Estado | Evidencia | Riesgo |
|---|---|---|---|
| Main | Estable. CI en verde en los últimos pushes | Runs de Actions sobre `main` del 30-11 (09:29, 08:51, 00:10): `success` | Bajo |
| Working tree | Limpio en la copia auditada | `git status` sin cambios en el worktree de `4a58296` | — |
| Ramas remotas | **51** (sin contar `main`). **32 ya integradas** (0 commits por delante) | Tabla de abajo, obtenida con la API `compare main...rama` | Bajo: ruido |
| Ramas con trabajo fuera de `main` | **18**, la mayoría muy atrasadas (54-197 commits por detrás) | Tabla de abajo | **Medio**: funciones fuera de `main` que pueden confundirse con funciones del producto |
| PRs abiertos | **#2, #6, #7, #28, #47** | API `pulls?state=all` | Ver detalle |
| PRs «fusionados» que no están en `main` | #1 (Agent Hub), #3 (coding agent real), #19 (app de escritorio Electron): se fusionaron en ramas intermedias apiladas, no en `main` | `feature/real-coding-agent` +14, `feature/agent-hub-foundation` +15, `claude/project-thread-3nd08p` +4 por delante de `main` | **Medio**: el historial de PRs sugiere funciones (coding agent, app de escritorio) que `main` no tiene |
| Código duplicado | No se ha encontrado código duplicado relevante en `main` (búsqueda estática). Sí hay **documentación duplicada** (§8) | — | Bajo |
| Versiones inconsistentes | Varias ADR en estado «Propuesta» aunque están implementadas (0019, 0022, 0023). README de la «v1.0» frente a la especificación APEX de unos 80 módulos | `docs/decisions/README.md` | Bajo-Medio: la documentación no refleja el estado real |

### Ramas con trabajo no integrado (commits por delante / por detrás de `main` · fecha del último commit)

| Rama | +/− | Último | Valoración |
|---|---|---|---|
| `feature/prompt-library-mvp` (PR #2 abierto) | +64/−196 | 25-11 | Obsoleta: la Biblioteca de prompts ya está en `main` (ADR-0025). **Cerrar** |
| `claude/prompt-library-id-xss` (PR #7 abierto) | +63/−196 | 22-11 | Dice corregir un XSS almacenado. En `main` todo el DOM se construye con `h()` y no hay `innerHTML` (§9). **VERIFY** con su prueba de concepto y cerrar |
| `fix/prompt-library-ci-trigger` | +63/−196 | 25-11 | Misma base que la anterior. Cerrar |
| `feat/agent-runtime-foundation` (PR #24 cerrado sin fusionar) | +31/−103 | 23-11 | Catálogo de agentes recuperado. Revisar si hay algo aprovechable para la P3; si no, archivar |
| `feat/frontend-redesign` | +26/−54 | 28-11 | El PR #30 se fusionó en otra base. Comprobar que no se perdió nada y borrar |
| `claude/coding-agent-hardening` (PR #6 abierto) y `feature/real-coding-agent` | +15 y +14/−197 | 21-22-11 | **Coding agent con herramientas de workspace: no está en `main`.** Útil como referencia para la P3; no fusionar tal cual |
| `feature/agent-hub-foundation` | +15/−197 | 23-11 | Arquitectura antigua de Agent Hub (aparcada). Archivar |
| `funding/initial-strategy-2026-11` | +13/−61 | 24-11 | Documentación de negocio sin PR. Decidir si va a `main` o a otro repositorio |
| `feat/career-assistant` (PR #47 abierto) | +5/−0 | 30-11 | **CI en rojo**: Bandit B608 (ver §8, BUG-1) |
| `claude/project-thread-3nd08p` | +4/−154 | 22-11 | App de escritorio Electron, hito 1. Fuera de `main` |
| `ci/windows-quality` (PR #28 abierto) | +3/−60 | 25-11 | CI para Windows. Rebasar o cerrar |
| `claude/project-thread-17a30v`, `docs/product-repository-transformation`, `feat/nexaro-dashboard-entry`, `security/conversation-isolation`, `fix/backup-missing-image` | +1 a +5 | 22-23-11 | Restos de PRs ya integrados por otra vía. Revisar y borrar |

**Recomendación:** borrar las 32 ramas ya integradas y decidir rama a rama sobre las 18 restantes. No fusionar nada automáticamente.

---

## 2. Arquitectura actual (solo lo que existe en `main`)

```text
NEXARO AI (monolito modular, ADR-0001; reglas de import verificadas por tests/unit/test_architecture.py)
├── apps/api/nexaro_api                 FastAPI · 121 rutas · 5.2k líneas
│   ├── main.py                         cabeceras de seguridad, CSP, límite de cuerpo, lifespan con migración fail-fast
│   ├── deps.py                         sesión, validación de Origin (CSRF), límites de generación
│   ├── assist.py                       complete_once: guardia + router + gateway para las experiencias
│   └── routers/                        auth, chat, agents, org_agents, prompts, documents, files, writing,
│                                       datalab, factory, learning, reasoning, projects, organizations,
│                                       api_keys (/api/v1/*), expenses, obsidian, dashboard, admin, health
├── products/                           4.7k líneas
│   ├── personal_ai                     chat, agentes (perfiles), agentes personales y de organización,
│   │                                   documentos (BM25), adjuntos, PDF, guardia de temas, biblioteca de prompts
│   ├── writing                         documentos con versiones y Natural Writing Engine
│   ├── factory                         encargos → requisitos → presupuesto → propuesta
│   ├── learning                        Learning Hub
│   ├── reasoning                       planificador determinista (sin ejecución)
│   ├── datalab, finance
├── packages/
│   ├── nexaro_core                     config, security (scrypt, tokens, rate limit, concurrencia), database
│   │                                   (WAL, migraciones 1-20), identity, organizations (RBAC), api_keys,
│   │                                   audit (append-only), files, obsidian (solo lectura), observability
│   └── ai_gateway                      Gateway (rutas, respaldo, cortacircuitos, reintentos, nube y presupuesto),
│                                       router (tarea → modelo), usage (coste y métricas), providers:
│                                       ollama · bedrock · sagemaker
├── frontend/                           ES Modules sin compilación, CSP sin inline, h() sin innerHTML · 6.8k JS + 1.7k CSS
│   └── views/                          29 vistas; el lanzador solo lista experiencias con API real
├── Docker                              imagen fijada por digest, usuario 10001, healthcheck;
│                                       compose: solo loopback, read_only, cap_drop ALL, límites de memoria/CPU/pids
├── infrastructure/aws/terraform        9 módulos: escritos, no aplicados (ADR-0006; AWS aparcado)
├── .github/workflows/ci.yml            quality · frontend · security · terraform · terraform-scan · docker
└── tests/                              unit · integration · security · frontend (jsdom + Chromium) · 15.8k líneas
```

---

## 3. Funcionalidades implementadas (verificadas)

La verificación son los tests ejecutados el 30-11-2026: **983 passed, 21 skipped, 0 failed** (los omitidos necesitan Docker).

- **Autenticación por sesión.** scrypt; solo se guarda el SHA-256 del token; cookie `HttpOnly` + `SameSite=Strict` + `Secure` configurable. Aprobación manual de cuentas y protección del último administrador. `nexaro_core/security`, `routers/auth.py:110-112`.
- **Autorización.** RBAC por organización con permisos y permisos por clave de API (`chat:write`, `conversations:read`). `nexaro_core/organizations`, `api_keys`.
- **CSRF.** Validación de `Origin` en cada escritura (`deps.validate_origin`), junto con `SameSite=Strict`.
- **Aislamiento entre usuarios.** Inventario automático que exige un test de aislamiento para cada ruta con parámetro: `tests/security/test_conversation_isolation.py::test_12e_*`.
- **Auditoría append-only** con triggers y redacción de claves sensibles. `nexaro_core/audit`.
- **Migraciones** versionadas con checksum, copia de seguridad previa y paridad PostgreSQL. La paridad se valida en CI con `NEXARO_REQUIRE_POSTGRES=1`.
- **Chat con Ollama**, con streaming SSE, historial acotado, selección de modelo por conversación y temperatura.
- **AI Gateway.** Respaldo entre proveedores, cortacircuitos, reintentos con backoff exponencial, nube desactivada por defecto y presupuesto mensual de nube. `ai_gateway/gateway.py:260-420`.
- **NEXARO Router (v1).** Ver §D.
- **Registro y gestión de modelos.** Lo que declara Ollama y lo medido (latencia, tokens/s, fallos); instalar y desinstalar modelos desde Administración. `model_registry.py`, `tests/integration/test_model_management.py`.
- **Documentos (BM25) con respuestas citadas.** Fragmentos delimitados como datos y numerados. `personal_ai/documents.py:258-334`.
- **Almacenamiento común de archivos.** Cuota, deduplicación SHA-256 y validación del contenido (no solo de la extensión). `nexaro_core/files`.
- **Writing** con versiones y Natural Writing Engine; **Fábrica**; **Learning Hub**; **Finanzas** (gastos y CSV); **Data Lab**; **Biblioteca de prompts**; **Obsidian** en solo lectura con defensa contra path traversal (`vault.py:51-63,155-163`).
- **Frontend.** Sistema de diseño con tokens, tema claro/oscuro, PWA y E2E jsdom contra la API real. Hay una prueba opcional en Chromium real.
- **Seguridad de la cadena de suministro en CI.** pip-audit, Bandit, SBOM CycloneDX, gitleaks sobre todo el historial, Trivy de la imagen (falla con HIGH/CRITICAL) y Trivy de Terraform.

## 4. Funcionalidades parciales

| Funcionalidad | Qué funciona | Qué falta |
|---|---|---|
| **RAG** | Subida de texto/PDF, troceado fijo de 1000 caracteres, BM25, contexto delimitado y citas `[n]` con fuentes | Embeddings, búsqueda semántica, reranking, DOCX y OCR. BM25 lee **todos** los fragmentos de la organización en cada consulta (O(n); por eso hay límites de 100 documentos) |
| **Agentes** | Registro de 7 perfiles integrados, agentes personales y agentes de organización con `agents:run`; la herramienta `documents` exige permiso | No hay *tool calling* por el modelo, planner ejecutable, orquestador, memoria, presupuesto por agente ni aprobación humana como política. **No es una arquitectura multiagente** y no debe presentarse como tal |
| **Planner** | Plan determinista por reglas, con pasos y criterios de éxito (`products/reasoning/planner.py`) | No ejecuta nada ni conecta con agentes |
| **Gobernanza** | Nube con *opt-in* y presupuesto, permisos por clave y por herramienta, auditoría, guardia de temas | Lista blanca/negra de modelos por organización, clasificación de datos, motor de políticas, panel de gobernanza |
| **Observabilidad** | Logs JSON con `request_id`, métricas de peticiones en memoria, uso por modelo/experiencia/agente, métricas de inferencia (TTFT, tokens/s), estado de operación (cgroups, disco, `quick_check`, copias) | Trazas (OpenTelemetry), exportación Prometheus, persistencia de métricas (se reinician con el proceso) |
| **Versionado de API** | `/api/v1/*` para las claves de API | El resto de rutas (`/api/...`) no tienen versión |
| **Contexto del modelo** | `num_ctx` fijo y configurable; ventana declarada por modelo en el registro | No hay adaptación del contexto por petición. **En Docker, `OLLAMA_NUM_CTX` de `.env` no tiene efecto** (BUG-2) |

## 5. Implementadas pero sin verificar

| Funcionalidad | Por qué no está verificada | Cómo verificarla |
|---|---|---|
| Proveedores Bedrock y SageMaker | Solo probados con dobles (README, ADR-0004) | Despliegue de prueba con credenciales y presupuesto acotado (está aparcado) |
| Coste por tokens en la nube | Depende de precios configurados (`BEDROCK_PRICE_*`) | Una llamada real y comparación con la factura |
| Evaluación de calidad de la IA (42 casos, ejecución de código en sandbox) | Necesita Ollama y Docker; 21 tests omitidos aquí por falta de Docker | `python scripts/quality_eval.py --run-code` en el ThinkPad |
| Infraestructura AWS (Terraform) | `validate` y Trivy pasan en CI, pero nunca se ha aplicado | `terraform plan` en una cuenta de pruebas |

## 6. Funcionalidades planificadas (documentación o esquema, sin implementación)

- **Embeddings y vector store.** Tablas `embeddings` en la migración 2; ningún código las usa. Se eligió RAG híbrido el 18-11, pero no está implementado.
- **Ejecución de agentes y tareas.** Tablas `agent_runs`, `tasks` y `agents` por organización: solo esquema (`ARCHITECTURE.md`, «Límites conocidos»).
- **Consensus Engine y Balance Loader.** Solo en `docs/APEX/*` y en el modelo de amenazas.
- **Especificación APEX de unos 80 módulos** (`docs/APEX/MASTER_ARCHITECTURE.md`). La gran mayoría no existe.

## 7. Funcionalidades que faltan

*Top-p* · OCR · DOCX en documentos · búsqueda semántica · reranking · *tool calling* real · orquestador · memoria de agentes · aprobación humana como política · consenso multimodelo · balanceo de carga entre modelos · lista blanca/negra de modelos · DLP / clasificación de datos · trazas distribuidas · métricas persistentes · CD y releases etiquetadas · Dependabot o Renovate · umbral mínimo de cobertura en CI · versionado de toda la API.

---

## 8. Bugs y deuda técnica (priorizados)

| ID | Prioridad | Problema | Evidencia | Corrección |
|---|---|---|---|---|
| **BUG-1** | **P0** | **CI en rojo en el PR #47:** Bandit B608 en el SQL dinámico de `products/career`. Columnas de listas fijas, así que no es una inyección real, pero falta la anotación `# nosec B608` que usa el resto del repositorio. **Error mío al preparar el PR:** solo puse `noqa: S608` para Ruff y no ejecuté Bandit en local | Job `security` del run 46412787723: `applications.py:166,186,300,305`, `profile.py:152,175,184…` | Añadir `# nosec B608 - columnas fijas` en esas líneas, con la misma convención que `files/service.py:191` (XS) |
| **BUG-2** | **P0** | **40 de las 58 variables de `.env.example` no llegan al contenedor:** `compose.yaml` no usa `env_file` y solo pasa 13 variables, 8 de ellas con valor literal que ignora `.env`. No tienen efecto en Docker, entre otras, `NEXARO_ENV` (las validaciones de producción nunca se activan), `NEXARO_ROUTER_MODEL_*`, `CHAT_REQUESTS_PER_MINUTE`, `AI_*`, `FACTORY_*`, `LOG_LEVEL` y `OLLAMA_NUM_CTX` | `compose.yaml:17-34`; `settings.py:16` (sin `env_file`); `.dockerignore:18` (excluye `.env`) | `env_file: .env` en el servicio `backend`, manteniendo en `environment` solo las rutas propias del contenedor; un test que compare `.env.example` con `docker compose config`; documentarlo (S) |
| DEBT-1 | P1 | Documentación dispersa que se contradice: 5 auditorías (`AUDIT_REPORT.md`, `AUDIT_V1.md`, `docs/APEX/AUDIT.md`, `docs/AUDIT_BASELINE_2026-11-24.md`, `docs/AUTH_AUDIT.md`), 3 roadmaps, 2 `IMPLEMENTATION_STATUS`, 2 `architecture` | `ls *.md docs/` | Una fuente por tema y lo histórico a `docs/archive/` (S) |
| DEBT-2 | P1 | ADR 0019, 0022 y 0023 en «Propuesta» aunque están implementadas | `docs/decisions/README.md` | Actualizar estados (XS) |
| DEBT-3 | P1 | 50 ramas remotas; 3 PRs fusionados contienen funciones que no están en `main` | §1 | Limpieza (S) |
| DEBT-4 | P2 | BM25 sin índice: lee todos los fragmentos de la organización en cada consulta | `documents.py:1-5` | Índice invertido o FTS5 de SQLite al abordar la P2 (M) |
| DEBT-5 | P2 | 6 `assert` en código de producción (desaparecen con `python -O`) | Bandit B101: `apps/api/nexaro_api/gateway.py:29,41`, `ai_gateway/gateway.py:405`, `agents.py:86`, `prompt_library.py:231,397` | Excepciones explícitas (XS) |
| DEBT-6 | P2 | Terraform de AWS (9 módulos) validado en cada PR pese a estar aparcado: coste de mantenimiento sin uso | `ci.yml` jobs `terraform*` | Mantenerlo como demostración de IaC o moverlo a una rama o carpeta archivada (decisión tuya) |
| DEBT-7 | P3 | Limitador de intentos y métricas en memoria del proceso | `ARCHITECTURE.md`, «Límites conocidos» | Aceptable con una sola instancia; documentado |

---

## 9. Seguridad

| Vulnerabilidad / riesgo | Severidad | Evidencia | Impacto | Recomendación |
|---|---|---|---|---|
| Configuración de Docker que ignora `.env` (BUG-2), incluido `NEXARO_ENV` | **Medium** | `compose.yaml:17-34`, `settings.py:182` (`_production_must_be_secure` nunca se ejecuta en el contenedor) | Quien despliegue cree activadas las protecciones de producción (cookie `Secure`, orígenes https) y no lo están. También los límites del chat | Ver BUG-2 |
| PR #7 dice corregir un XSS almacenado por id de prompt | **Informational** (no reproducido) | En `main`: `dom.js:1-21` (`h()` usa `setAttribute`/`TextNode`), cero `innerHTML` en `frontend/js`, CSP `script-src 'self'` | Si existiera, se ejecutaría código en la sesión del usuario. La CSP y `h()` lo mitigan por diseño | VERIFY con la prueba de concepto del PR #7 contra `main` y cerrarlo |
| Imagen de Ollama sin fijar (`ollama/ollama:latest`) en el perfil incluido | Low | `compose.yaml:83` (ya marcado como ASSUMPTION) | Una actualización puede cambiar el comportamiento sin control | Fijar la versión o el digest |
| `assert` como validación en producción | Low | DEBT-5 | Con `-O` se pierden comprobaciones de configuración | DEBT-5 |
| Guardia de temas por expresiones regulares | Informational | ADR-0019 («Propuesta»), `guard.py` | Se puede eludir; está diseñada para dar falsos negativos | Aceptado: el prompt de sistema tampoco contiene esos datos |
| Instalación de modelos arbitrarios desde Administración | Informational | ADR-0033 | Solo administradores; posible consumo de disco | Lista de modelos permitidos en la P6 |

**Controles verificados como correctos:**
- **Contraseñas y sesiones:** scrypt; solo se guarda el hash del token de sesión; cookies `HttpOnly`/`Strict`.
- **Peticiones:** CSRF por Origin; límite de tamaño del cuerpo; límites de intentos y de generaciones (global y por usuario).
- **Cabeceras:** CSP estricta sin inline, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, HSTS en producción.
- **SQL:** siempre parametrizado. Las 17 f-strings tienen motivo documentado y hay un test (`tests/security/test_sql_injection.py`).
- **Archivos:** subidas validadas por contenido; Obsidian a salvo de path traversal.
- **Prompt injection:** el texto no fiable se delimita en chat, documentos, adjuntos, Writing y Fábrica (`attachments.py:21`, `documents.py:311-334`, `naturalize.py:199`, `factory/assist.py:18`). No hay ejecución de herramientas por el modelo, así que el impacto de una inyección es limitado.
- **Contenedor:** usuario no root, sistema de ficheros de solo lectura, `cap_drop ALL`, `no-new-privileges`, puerto solo en loopback y Ollama sin puertos publicados.
- **Repositorio y dependencias:** secretos fuera de la imagen; gitleaks sobre todo el historial; **pip-audit sin vulnerabilidades conocidas**; **Bandit (medium+) limpio en `main`**.

**SSRF:** no aplica a `main`, que no hace peticiones salientes salvo a Ollama. El PR #47 añade lectura de URLs con defensa SSRF (ADR-0038).

---

## 10. Testing (resultados reales, 30-11-2026, Python 3.13 sobre `main`)

| Suite | Resultado |
|---|---|
| `pytest tests` | **983 passed, 21 skipped, 0 failed** (153 s) |
| Cobertura (`--cov=packages,products,apps`, ramas) | **94 %** (5.969 sentencias, 260 sin cubrir). Lo menos cubierto: `gateway.py` de la app (77 %), `system_status.py` (83 %), `ollama/provider.py` (85 %) |
| Omitidos | 21: sandbox de Docker para la evaluación de IA y servidores reales que no hay en este entorno |
| E2E del frontend (jsdom contra la API real) | 52 comprobaciones OK en `main` (53 con el PR #47) |
| Seguridad | 19 archivos en `tests/security`: aislamiento con inventario de rutas, inyección SQL, abuso y límites, sesiones |
| Evaluación de IA | 42 casos deterministas sin juez LLM (`AI_EVALUATION.md`). No se ejecuta en CI: necesita Ollama |

**Huecos:**
- No hay umbral mínimo de cobertura en CI.
- No hay tests de *prompt injection* como suite propia (solo casos sueltos).
- No hay benchmark del Router.
- Los tests de accesibilidad son parciales: atributos ARIA comprobados en el E2E, pero sin axe-core.

## 11. CI/CD

| Etapa | Estado |
|---|---|
| Lint y formato (ruff) | ✅ |
| Tipos (mypy estricto) | ✅ |
| Tests unitarios, integración y seguridad, con cobertura | ✅ (sin umbral) |
| Paridad PostgreSQL real | ✅ (`NEXARO_REQUIRE_POSTGRES=1`) |
| E2E del frontend | ✅ |
| Escaneo de dependencias, SAST, SBOM y secretos | ✅ |
| Build de Docker, Trivy (falla con HIGH/CRITICAL) y healthcheck | ✅ |
| Terraform `validate` y Trivy de configuración | ✅ (este último informativo: `exit-code: 0`) |
| Dependabot / Renovate | ❌ |
| Umbral de cobertura | ❌ |
| Releases etiquetadas y automatizadas | ❌ |
| CD (despliegue) | ❌ (manual en el ThinkPad) |
| Protección de rama `main` | UNKNOWN (no visible sin permisos de administración del repositorio) |

---

## 12. Matriz maestra

| ID | Categoría | Funcionalidad | Estado | Evidencia | Tests | Riesgo | Prioridad |
|---|---|---|---|---|---|---|---|
| CP-1 | Core | Monolito modular con reglas de import | IMPLEMENTED | `test_architecture.py` | Sí | Bajo | — |
| CP-2 | Core | Configuración por entorno | **BROKEN en Docker** | BUG-2 | No | Medio | P0 |
| BE-1 | Backend | API REST FastAPI (121 rutas) | IMPLEMENTED | `routers/` | Sí | Bajo | — |
| BE-2 | Backend | Versionado de API | PARTIAL | Solo `/api/v1/*` | Sí | Bajo | P3 |
| BE-3 | Backend | OpenAPI | IMPLEMENTED (desactivada en compose) | `API_DOCS=false` | — | Bajo | — |
| BE-4 | Backend | Health y readiness | IMPLEMENTED | `routers/health.py`, healthcheck de Docker | Sí | Bajo | — |
| BE-5 | Backend | Concurrencia (límites global y por usuario, 503) | IMPLEMENTED | `security/concurrency.py` | Sí | Bajo | — |
| FE-1 | Frontend | 29 vistas con API real, sin datos de prueba | IMPLEMENTED | `experiences.js:1-4` (regla) | E2E | Bajo | — |
| FE-2 | Frontend | Accesibilidad | PARTIAL | `aria-*` en vistas; sin axe | Parcial | Medio | P1 |
| FE-3 | Frontend | Responsive | IMPLEMENTED | `browser.mjs` (390 px) | Chromium | Bajo | — |
| AI-1 | Proveedores | Ollama | IMPLEMENTED | `providers/ollama` | Sí | Bajo | — |
| AI-2 | Proveedores | Bedrock / SageMaker | IMPLEMENTED_UNVERIFIED | Solo dobles | Dobles | Bajo (aparcado) | — |
| AI-3 | Proveedores | Streaming, temperatura | IMPLEMENTED | `gateway.stream` | Sí | Bajo | — |
| AI-4 | Proveedores | Top-p | NOT_IMPLEMENTED | `schemas.py` | — | Bajo | P3 |
| AI-5 | Proveedores | Recuento de tokens y coste | IMPLEMENTED (tokens según el proveedor; coste solo en nube) | `usage.py`, `InferenceMetrics` | Sí | Bajo | — |
| AI-6 | Proveedores | Registro y gestión de modelos | IMPLEMENTED | `model_registry.py`, ADR-0033 | Sí | Bajo | — |
| RT-1 | Router | Clasificación de tarea → modelo instalado preferido | IMPLEMENTED | `ai_gateway/router.py` | Sí | Bajo | — |
| RT-2 | Router | Respaldo, reintentos, cortacircuitos | IMPLEMENTED | `gateway.py:260-420` | Sí | Bajo | — |
| RT-3 | Router | Privacidad (nube opt-in y presupuesto) | IMPLEMENTED | `gateway._denial` | Sí | Bajo | — |
| RT-4 | Router | Puntuación por latencia, capacidad o coste medidos | NOT_IMPLEMENTED | — | — | — | P1 |
| RT-5 | Router | Explicación de la decisión | PARTIAL (`routing.to_dict` en la respuesta; sin histórico) | `router.py` | Sí | Bajo | P1 |
| AG-1 | Agentes | Registro (integrados, personales, de organización) | IMPLEMENTED | `agents.py`, `custom_agents.py`, `org_agents.py` | Sí | Bajo | — |
| AG-2 | Agentes | Permisos de herramienta | IMPLEMENTED (1 herramienta) | `TOOL_PERMISSIONS` | Sí | Bajo | — |
| AG-3 | Agentes | Tool calling por el modelo | NOT_IMPLEMENTED en `main` | Solo en ramas sin fusionar (§1) | — | — | P3 |
| AG-4 | Agentes | Orquestador y memoria | NOT_IMPLEMENTED | `agent_runs` solo esquema | — | — | P3 |
| PL-1 | Planner | Plan determinista | PARTIAL | `reasoning/planner.py` | Sí | Bajo | P3 |
| RAG-1 | RAG | Subida TXT/MD/PDF, extracción | IMPLEMENTED | `documents.py`, `pdf.py` | Sí | Bajo | — |
| RAG-2 | RAG | DOCX, OCR | NOT_IMPLEMENTED | — | — | — | P2 |
| RAG-3 | RAG | Búsqueda léxica BM25 con citas | IMPLEMENTED | `documents.py:258-334` | Sí | Bajo | — |
| RAG-4 | RAG | Embeddings y búsqueda semántica | PLANNED | Tabla `embeddings` sin uso | — | — | **P2** |
| RAG-5 | RAG | Reranking | NOT_IMPLEMENTED | — | — | — | P2 |
| KM-1 | Conocimiento | Aislamiento por organización (RLS en PostgreSQL) | IMPLEMENTED | `test_postgres_schema.py` | Sí (CI) | Bajo | — |
| CE-1 | Consenso | Consensus Engine | NOT_IMPLEMENTED | Solo `docs/APEX` | — | — | P4 (aplazar) |
| BL-1 | Balance | Balance Loader | NOT_IMPLEMENTED | Solo `docs/APEX` | — | — | Descartar como módulo (§16) |
| SEC-1 | Seguridad IA | Delimitación de contenido no fiable | IMPLEMENTED | §9 | Parcial | Bajo | P6 (suite propia) |
| SEC-2 | Seguridad IA | Guardia de temas internos | IMPLEMENTED (best-effort) | `guard.py` | Sí | Bajo | — |
| GOV-1 | Gobernanza | Política de nube y presupuesto | IMPLEMENTED | `policy.py` | Sí | Bajo | — |
| GOV-2 | Gobernanza | Lista de modelos permitidos/denegados, clasificación de datos | NOT_IMPLEMENTED | — | — | — | P6 |
| AUTH-1 | Autenticación | Sesiones, aprobación, bloqueo | IMPLEMENTED | `identity`, `auth.py` | Sí | Bajo | — |
| AUTHZ-1 | Autorización | RBAC por organización y scopes de API | IMPLEMENTED | `organizations`, `api_keys` | Sí | Bajo | — |
| DB-1 | Base de datos | SQLite WAL, migraciones con checksum | IMPLEMENTED | `database/` | Sí | Bajo | — |
| DB-2 | Base de datos | Acceso a PostgreSQL | PARTIAL (DDL validado; sin capa de acceso) | `ARCHITECTURE.md` | DDL | Bajo | — |
| OBS-1 | Observabilidad | Logs estructurados y métricas | PARTIAL | §4 | Sí | Bajo | P7 |
| TEST-1 | Testing | Suite automatizada (94 %) | IMPLEMENTED | §10 | — | Bajo | — |
| TEST-2 | Testing | Evaluación de IA en CI | NOT_IMPLEMENTED (manual) | `AI_EVALUATION.md` | Manual | Medio | P1 |
| OPS-1 | DevOps | CI completa (calidad, seguridad, Docker) | IMPLEMENTED | `ci.yml` | — | Bajo | — |
| OPS-2 | DevOps | Releases, CD, Dependabot | NOT_IMPLEMENTED | — | — | Bajo | P7 |
| OPS-3 | DevOps | Copias de seguridad y restauración | IMPLEMENTED | `BACKUP_RESTORE.md`, `scripts/backup` | Sí | Bajo | — |
| DOC-1 | Documentación | README, arquitectura, API, seguridad, despliegue, ADR (36) | IMPLEMENTED (con dispersión: DEBT-1) | raíz y `docs/` | — | Medio | P0 |
| DEP-1 | Despliegue | Docker Compose local (ThinkPad/Mac) | IMPLEMENTED (con BUG-2) | `compose.yaml` | CI | Medio | P0 |
| DEP-2 | Despliegue | AWS | PLANNED (Terraform no aplicado) | ADR-0006 | validate | Bajo | — |

---

## 13. Roadmap

### P0 — Foundation & Stabilization

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Corregir la CI del PR #47 (BUG-1) | P0 | — | XS | Job `security` en verde |
| Configuración de Docker (BUG-2) | P0 | — | S | Test que falla si una variable de `.env.example` no llega al contenedor; `NEXARO_ENV=production` activa sus validaciones en Docker |
| Limpieza de ramas y PRs (§1) | P0 | — | S | 0 ramas integradas sin borrar; los PRs #2, #6, #7 y #28 cerrados o decididos, con su motivo |
| Consolidar la documentación (DEBT-1, DEBT-2) | P0 | — | S | Una fuente por tema; estados de las ADR correctos; `docs/archive/` |
| Umbral de cobertura en CI (≥ 90 %) | P0 | — | XS | `--cov-fail-under=90` |

### P1 — AI Router

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Historial de decisiones del Router (tarea, candidatos, elegido, motivo) | P1 | P0 | S | Tabla o columna en `model_usage`; visible en Administración |
| Puntuación con métricas **medidas** del registro | P1 | Historial | M | Fórmula documentada (abajo); test determinista |
| Benchmark reproducible por tarea (sobre `scripts/eval`) | P1 | — | M | Informe por modelo y tarea: acierto, latencia p50/p95, tokens/s |
| Evaluación de IA programada (no en cada PR: necesita Ollama) | P1 | Benchmark | S | Ejecución semanal en el ThinkPad con informe guardado |

**Fórmula propuesta** (solo con métricas que ya existen o que el benchmark generará):

`score = w_q·Q + w_l·(1 − L/L_max) + w_a·A + w_c·C − ∞·[viola privacidad]`

- **Q:** acierto en el benchmark de esa tarea.
- **L:** latencia p50 medida.
- **A:** 1 − tasa de fallos (registro).
- **C:** ventana de contexto suficiente para la petición (0/1).

El coste solo cuenta si hay proveedor en la nube. Pesos por tarea, configurables y versionados.

### P2 — RAG

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Índice léxico (FTS5) en lugar de BM25 en memoria | P2 | P0 | M | Latencia estable con 1000 documentos |
| Embeddings locales (Ollama) en la tabla `embeddings` ya existente | P2 | — | M | Indexación incremental; sin dependencias pesadas |
| Recuperación híbrida (BM25 + coseno, fusión RRF) | P2 | Embeddings | M | — |
| Conjunto de evaluación de recuperación | P2 | Híbrida | M | recall@5 y MRR medidos, comparados léxico frente a híbrido |
| DOCX con defensas contra zip bomb | P2 | — | S | Tests con archivos maliciosos |
| Reranking | P3 | Evaluación | M | Solo si mejora recall@5 de forma medible |

### P3 — Agent Platform

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Tool calling real con 2-3 herramientas de solo lectura | P3 | P2 | L | Tool calling nativo de Ollama, validado; permisos por herramienta; `agent_runs` registrado |
| Aprobación humana para herramientas con efectos | P3 | Tool calling | M | Ninguna escritura sin confirmación; test que intenta saltársela |
| Límites por ejecución (pasos, tokens, tiempo) | P3 | Tool calling | S | Se cortan y se registran |
| Revisar el coding agent de las ramas antiguas como referencia | P3 | — | S | Decisión documentada en una ADR |

### P4 — Consensus Engine (aplazar)

Solo tiene sentido con al menos dos modelos de calidad comparable. Con un modelo de 3B en CPU, cada respuesta por consenso multiplica la latencia por N. Si se hace, debe hacerse como **herramienta de evaluación** (comparar las respuestas de dos modelos sobre el benchmark), no como ruta del chat.

### P5 — Balance Loader

**No como módulo independiente** (ver §16). Se integra en el Router como término de disponibilidad (cola, cortacircuitos) cuando haya al menos dos proveedores o máquinas.

### P6 — AI Security & Governance

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Suite de prompt injection (directa e indirecta, vía documentos y adjuntos) | P1 | — | M | Casos en CI con el proveedor simulado y casos con modelo real en la evaluación |
| Lista de modelos permitidos por organización | P2 | P1 | S | Un modelo no permitido no se puede elegir ni instalar |
| Política de datos (qué puede salir a la nube) | P2 | — | M | Aplicada en el gateway; auditada |

### P7 — Observability & Production Readiness

| Tarea | Prioridad | Dependencias | Complejidad | Criterios de aceptación |
|---|---|---|---|---|
| Métricas persistentes y exportación Prometheus | P2 | — | M | Sobreviven a reinicios |
| Trazas por petición (petición → router → modelo → herramientas) | P3 | P3 | M | Una petición se reconstruye desde los logs |
| Releases etiquetadas con changelog y Dependabot | P2 | — | S | `v1.x` publicada desde CI |
| Demo reproducible (`make demo` con datos de ejemplo) | **P1** | P0 | M | Un tercero la levanta en menos de 10 minutos siguiendo el README |

---

## 14. Plan de ejecución (orden exacto)

1. **BUG-1:** dejar en verde el PR #47 (XS) y fusionarlo si lo apruebas.
2. **BUG-2:** configuración de Docker, con su test.
3. Limpieza de ramas y PRs, y consolidación de la documentación.
4. Umbral de cobertura en CI y Dependabot.
5. **Demo reproducible** y README de portfolio (antes de seguir añadiendo funciones).
6. Router v1.5: historial de decisiones y benchmark.
7. Suite de prompt injection.
8. RAG híbrido con evaluación de recuperación.
9. Tool calling con aprobación humana sobre un flujo real (Empleo o Fábrica).
10. Observabilidad persistente y releases.

## 15. Portfolio profesional

| Funcionalidad | Valor profesional | Dificultad | Evidencia que demuestra |
|---|---|---|---|
| AI Router | Alto si se mide; bajo si es solo regex | M | Decisiones basadas en datos, trade-offs |
| RAG | **Muy alto** (lo que más piden en IA aplicada) | M | Recuperación evaluada (recall@k), no solo «sube un PDF» |
| Multi-agent | Alto pero arriesgado: fácil de exagerar | L | Tool calling seguro con aprobación humana |
| Security | **Muy alto** y ya fuerte | — | Modelo de amenazas, aislamiento, CSP, CI de seguridad |
| CI/CD | Alto y ya fuerte | — | Pipeline completo con SAST, SBOM y escaneo de imagen |
| Docker | Alto y ya fuerte (falta BUG-2) | — | Endurecimiento real del contenedor |
| Testing | **Muy alto** | — | 94 % de cobertura e inventario de aislamiento por ruta |
| Observability | Medio | M | Métricas de inferencia propias |
| Governance | Medio-alto (diferenciador en consultoría) | M | Política de nube y auditoría |
| API | Alto | — | Claves con scopes, `/api/v1` |

Valor por perfil:

| Perfil | Lo más relevante del proyecto |
|---|---|
| Backend y Python Developer | **Muy alto** con lo que ya existe |
| Software Engineer, DevOps y Security Engineer | Alto |
| AI Engineer / AI Developer | Medio hoy; alto tras P1, P2 y P3 |
| Cloud Engineer | Bajo-medio: el Terraform no aplicado no se puede demostrar funcionando |

**Checklist de criterios de éxito** (con la evidencia de hoy):

| Criterio | Estado |
|---|---|
| Instalación reproducible | ⚠️ PARTIAL (BUG-2 y sin `make demo`) |
| Docker Compose funcional | ⚠️ PARTIAL (BUG-2) |
| Backend estable | ✅ |
| API documentada | ✅ (`API.md`) |
| Autenticación y autorización | ✅ |
| Tests automatizados y CI | ✅ |
| AI Router funcional | ✅ (v1, reglas) |
| Routing documentado | ✅ (ADR-0032) |
| Fallback | ✅ |
| Métricas | ⚠️ PARTIAL |
| RAG funcional | ⚠️ PARTIAL (léxico) |
| Fuentes verificables | ✅ |
| Sistema multiagente | ❌ |
| Tool permissions | ⚠️ PARTIAL (1 herramienta) |
| Seguridad básica auditada | ✅ |
| AI Security testing | ⚠️ PARTIAL |
| Observabilidad | ⚠️ PARTIAL |
| Documentación | ⚠️ PARTIAL (dispersa) |
| README profesional | ⚠️ PARTIAL |
| Arquitectura documentada | ✅ |
| Demo reproducible | ❌ |

---

## 16. Recomendación final

**¿Qué nivel tiene hoy?**
Plataforma backend de nivel profesional en seguridad, testing y operación, comparable a un proyecto interno bien llevado. En la capa de IA es un buen cliente de modelos locales con gateway, no todavía una plataforma de IA.

**Lo mejor que ya está construido:**
- La disciplina de ingeniería: 36 ADR, inventario de aislamiento por ruta, CI de seguridad y contenedor endurecido.
- El AI Gateway, con respaldo, cortacircuitos y política de nube con presupuesto.
- El patrón «la IA propone, la persona decide» con cálculos deterministas (Fábrica, Empleo).

**Debilidades:**
- La configuración de Docker (BUG-2).
- La distancia entre lo que dice la documentación (APEX, 80 módulos, consenso, balance loader) y el código.
- RAG solo léxico, sin uso real de herramientas y sin evaluación continua de la IA.
- Ramas con funciones fuera de `main`.

**Lo que está sobredimensionado:**
- La especificación APEX.
- El Terraform de AWS sin aplicar.
- El número de experiencias (amplitud frente a profundidad).
- La documentación duplicada.

**Lo que debería descartarse:**
- El **Balance Loader como módulo propio**. Con un Ollama de `NUM_PARALLEL=1` en una sola máquina no hay nada que balancear. Lo que existe (límites de concurrencia y cortacircuitos) basta; cuando haya varios proveedores será un término de la puntuación del Router, no otro módulo.
- El **Consensus Engine en el chat**, por latencia y coste. Como mucho, como herramienta de evaluación.
- Llamar «agentes» a perfiles de prompt en cualquier material de portfolio.

**Qué desarrollar primero:** P0 (BUG-1, BUG-2, limpieza y demo reproducible). Después, RAG evaluado y Router medido.

**Las cinco cosas que más valor darían:**
1. Demo reproducible con un README de portfolio y un diagrama de arquitectura.
2. RAG híbrido con métricas de recuperación.
3. Router con benchmark y decisiones registradas.
4. Suite de prompt injection en CI.
5. Un flujo con tool calling real y aprobación humana.

**¿Qué demuestra hoy sobre su desarrollador?**
Criterio de arquitectura, seguridad aplicada, cultura de tests y de decisiones documentadas.

Una advertencia directa: el historial (PR #1 a #46 entre el 21 y el 30 de noviembre, unos 1000 tests) deja claro a cualquier revisor que el desarrollo está muy asistido por IA. No es un problema si se presenta con transparencia, pero en una entrevista técnica te pedirán explicar y modificar el código en directo. Lo que más credibilidad da es poder defender cada decisión de las ADR y hacer tú algunas partes de las fases P1 y P2.

**¿Qué podría demostrar con el roadmap completado?**
Ingeniería de IA aplicada de punta a punta:
- recuperación evaluada;
- routing basado en datos;
- agentes con permisos y aprobación;
- seguridad específica de IA;
- observabilidad.

Es exactamente el perfil que buscan consultoras como Indra, Accenture, Capgemini o Deloitte para equipos de IA aplicada.

---

*Siguiente paso: tu aprobación de la fase P0. Hasta entonces no se modifica nada.*
