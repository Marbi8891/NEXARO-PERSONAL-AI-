# APEX — Fase 0: auditoría del repositorio

- **Fecha:** 2026-11-30
- **Base:** `main` en `0174537` (tras PR #43, Fábrica fase 1)
- **Método:** lectura del código, migraciones, rutas y tests de este commit. No se ha medido nada en
  el equipo de despliegue (ThinkPad T480, CPU sin GPU): lo que depende de él va marcado **VERIFY**.

Este documento responde a la especificación «NEXARO AI — APEX MASTER SYSTEM UPGRADE». Su regla
central es no duplicar lo que ya existe, así que cada módulo pedido se contrasta con el código real.

## 1. Arquitectura actual

Monolito modular. Una sola réplica, pensado para uso personal y pequeños equipos.

| Capa | Dónde | Qué hay |
|---|---|---|
| API | `apps/api/nexaro_api/` | FastAPI, 20 routers, sesiones con cookie + `Origin`, claves de API con ámbitos, límites de tasa, `request_id` |
| Gateway de modelos | `packages/ai_gateway/` | Único camino a los modelos: proveedores Ollama, Bedrock y SageMaker; reintentos con backoff, *circuit breaker* por proveedor, presupuesto mensual de nube, registro de uso y coste, NEXARO Router por reglas |
| Núcleo | `packages/nexaro_core/` | Identidad, organizaciones y permisos, auditoría, archivos, configuración (pydantic-settings), migraciones SQLite/PostgreSQL, observabilidad (logs JSON y métricas en memoria) |
| Productos | `products/` | `personal_ai` (chat, agentes, documentos, prompts, proyectos, guardia de temas), `writing` (+ Natural Writing Engine), `datalab`, `finance`, `learning`, `reasoning` (planificador determinista), `factory` |
| Frontend | `frontend/` | JS vanilla con módulos ES, sin framework ni build; DOM con `h()`, sin `innerHTML` |
| Datos | migraciones 2-20 | SQLite por defecto, PostgreSQL con paridad comprobada por test |
| Despliegue | `compose.yaml`, `Dockerfile`, `infrastructure/` | `backend` + `ollama` opcional por perfil; Terraform estático para AWS (no desplegado) |
| CI | `.github/workflows/ci.yml` | quality (ruff, mypy, pytest), security (bandit, pip-audit), frontend (jsdom + navegador), docker, terraform-scan |

Tamaño: unas 13.700 líneas de Python en `apps`, `packages` y `products`; 704 funciones de test
(988 tests con parametrización en SQLite, 994 en PostgreSQL en la última ejecución).

## 2. Módulos APEX frente al código real

Estados: **Existe** (implementado y con tests), **Parcial**, **Reservado** (tabla o hueco sin
lógica), **No existe**.

### Infraestructura de modelos (secciones 4-6 de la especificación)

| Módulo | Estado | Evidencia y límites |
|---|---|---|
| AI Router | **Parcial** | `ai_gateway/router.py`: 4 tareas por expresiones regulares (coding, writing, reasoning, general), elige entre modelos instalados y expone `{task, model, fallback, reason}`. No estima complejidad, tokens, coste ni latencia; no hay políticas (fastest, local only...) |
| Provider Manager | **Existe** | `providers/base.py` + 3 adaptadores. Falta un adaptador OpenAI-compatible |
| Model Fallback | **Existe** | Rutas de respaldo por proveedor, clasificación de errores (`errors.py`, `aws_errors.py`), reintentos solo ante indisponibilidad, breaker |
| Model Registry | **Parcial** | `GET /api/models` lista lo instalado en vivo; tabla `model_providers` reservada sin uso. No guarda capacidades, ventana de contexto ni métricas por modelo |
| Gestión de modelos | **Existe** | Instalar con progreso y desinstalar (ADR-0033) |
| Health Monitor | **Parcial** | `describe()` (breaker y fallos por ruta), `/api/health/*` y `GET /api/admin/status` con rendimiento por modelo de las últimas 24 h (TTFT, carga, tokens/s, cargas en frío) desde `model_usage`. Sin tasa de error por modelo en el panel |
| Balance Loader | **Parcial** | `system_status.py` (panel Operaciones) mide carga de CPU, cuota de cgroup, memoria del contenedor, RSS y disco, y devuelve `null` si no puede medir. `ConcurrencyGuard` limita las generaciones simultáneas (global y por usuario) y rechaza al instante con 503/429 (backpressure, sin cola ilimitada) en chat, documentos, claves de API y `complete_once`. Falta: modelos cargados en Ollama (`/api/ps`, no se usa) y ver cuántas generaciones hay en curso |
| Benchmark Engine | **Parcial** | `tests/unit/test_quality_eval.py` y `AI_EVALUATION.md`: evaluación con casos fijos, sin ejecución periódica ni resultados guardados |
| Cost Optimizer | **Parcial** | Coste real de nube y presupuesto con bloqueo; para local solo tokens y latencia (correcto: no inventa euros) |
| Cache Manager | **No existe** | |
| Context Optimizer | **Parcial** | Límite de caracteres de entrada, recorte del historial; sin resumen de conversación |

### Cognición (7-15)

| Módulo | Estado | Evidencia y límites |
|---|---|---|
| Reasoning / Planner | **Parcial** | `products/reasoning/planner.py` + `POST /api/reasoning/plan`: plan determinista sin ejecución, sin persistencia y **sin interfaz** |
| Reflection, Critic, Consensus, Confidence, Fact Verification | **No existe** | El Natural Writing Engine tiene una comprobación de fidelidad por reglas (cifras, fechas, nombres) reutilizable como pieza de verificación |

### Agentes, tareas y flujos (9-10, 27-28)

| Módulo | Estado | Evidencia y límites |
|---|---|---|
| Agent Registry | **Parcial** | 6 agentes integrados + personales + de organización + agente por proyecto. Un agente es un **perfil de prompt** con una herramienta posible («documents»), no un ejecutor |
| Multi-Agent Orchestrator | **No existe** | Tablas `agents` y `agent_runs` reservadas sin uso |
| Task Manager | **Reservado** | Tabla `tasks` (migración 2) sin API; la Fábrica guarda su desglose aparte (ADR-0036) |
| Workflow Engine | **No existe** | |

### Memoria y conocimiento (17-26)

| Módulo | Estado | Evidencia y límites |
|---|---|---|
| RAG | **Parcial** | Fragmentos + BM25 en Python con fuentes citadas. Tabla `embeddings` reservada: sin búsqueda vectorial |
| Document Intelligence | **Parcial** | Texto, Markdown y PDF (extracción); CSV/JSON en Data Lab (navegador). Sin DOCX, XLSX ni OCR |
| Memory Engine | **No existe** | Solo historial de conversaciones e instrucciones de proyecto/agente |
| Knowledge Graph, Source Reliability, Information Fusion, Knowledge Update | **No existe** | |

### Confianza y gobierno (29-41)

| Módulo | Estado | Evidencia y límites |
|---|---|---|
| Autenticación y autorización | **Existe** | Sesiones, CSRF por `Origin`, roles de plataforma y de organización, ámbitos de clave, aislamiento por propietario con tests de inventario de rutas |
| Audit Engine | **Existe** | `audit/service.py`, búsqueda y filtros en Administración, sin contenido sensible |
| Prompt Injection Shield | **Parcial** | Contenido externo delimitado como datos (documentos, Writing, Fábrica), cierre de delimitadores escapado, respuestas del modelo tratadas como texto. No hay detector |
| Guardia de temas | **Existe** | `guard.py`: bloquea preguntas sobre la infraestructura interna antes del modelo |
| Rate limiting | **Existe** | `security/rate_limit.py`, `limits.py` |
| Secretos | **Existe** | Variables de entorno, claves de API con hash y prefijo, logs sin cuerpos |
| Privacy / política de nube | **Parcial** | La nube exige activación explícita y presupuesto; no hay ajustes de retención por usuario |
| Permission, Policy, Risk, Human Approval, DLP, Action Engine | **No existe** | Hoy no hay acciones que gobernar: los agentes no ejecutan nada |
| Sandbox | **Parcial** | Solo en la evaluación de calidad (Docker `python:3.12-slim`, test omitido sin Docker) |

### Motores especializados (16, 42-59)

| Módulo | Estado |
|---|---|
| Natural Writing Engine | **Existe** (ADR-0034) |
| Data Analyst | **Existe** en el navegador (Data Lab) con pregunta a la IA sobre el resumen |
| Learning | **Existe** (Learning Hub, ADR-0032) |
| Writing (resumir, tono, traducir) | **Parcial** dentro del asistente de Writing |
| Code, Code Review, Debugging, Test Generation, Repository Intelligence, Git, Terminal, Browser, DevOps | **No existe** (agente «developer» = perfil de prompt) |
| Vision, Voice | **No existe** |
| Presentation, Email, Creative | **No existe** como motor; Writing tiene tipos de documento |

### Evaluación y adaptación (61-69)

| Módulo | Estado |
|---|---|
| Logs estructurados y métricas | **Existe** (en memoria, una réplica) |
| Traces, timelines de tareas | **No existe** |
| Feedback, Performance Learning, Prompt Optimizer, Agent Evaluation, Failure Learning, A/B | **No existe**. La Biblioteca de prompts tiene versiones (`prompt_versions`), no evaluación |

## 3. Funcionalidades rotas

Ninguna detectada en esta revisión. La batería completa pasa en SQLite y PostgreSQL. Lo que nunca
se ha comprobado aquí con un modelo real sigue como **NOT_VERIFIED** en `IMPLEMENTATION_STATUS.md`.

## 4. Duplicidades y deuda técnica

1. **Tablas reservadas sin uso** desde la migración 2: `model_providers`, `embeddings`, `agents`,
   `agent_runs`, `tasks`, `roles`, `permissions`. Riesgo: construir APEX en tablas nuevas y dejar
   estas como ruido. Decisión pendiente: usarlas o retirarlas con una migración (no se borra nada
   sin autorización).
2. **Dos estados de implementación:** `IMPLEMENTATION_STATUS.md` (raíz) y el que pide APEX en
   `docs/APEX/`. Para no duplicar, `docs/APEX/IMPLEMENTATION_STATUS.md` solo sigue los módulos
   APEX y remite al de la raíz para el MVP.
3. **Planificador sin interfaz** (`/api/reasoning/plan`): código que el usuario no puede usar.
4. **Métricas de peticiones en memoria:** se pierden al reiniciar (las de inferencia sí se guardan
   en `model_usage`).
5. **El router clasifica por palabras clave:** falsos positivos conocidos («docker» → coding).

## 5. Riesgos de seguridad

No hay vulnerabilidades abiertas conocidas en el código actual. Los riesgos están en lo que APEX
añadiría:

- **Ejecución de acciones** (terminal, git, navegador, Docker) por agentes: hoy la superficie es
  cero. Cualquier ejecución debe nacer con sandbox, permisos en servidor y aprobación humana, o no
  existir. **NEEDS_HUMAN** antes de empezar (es la misma decisión que la fase 3 de la Fábrica).
- **Conexión a herramientas externas (MCP, APIs):** convierte texto no fiable en acciones; exige
  el Action Engine con política y riesgo antes que cualquier herramienta.
- **Memoria automática:** guardar datos personales sin control choca con privacidad. Solo memoria
  explícita y editable.
- **Proveedores externos:** hoy bloqueados por defecto; un DLP solo tiene sentido si se activan.

## 6. Límites de arquitectura y del equipo

- **Hardware de despliegue:** T480 sin GPU, modelos de ~3B en CPU. **VERIFY** la latencia real; en
  CPU una respuesta larga tarda decenas de segundos. Consenso multimodelo, crítico + revisión o
  varios agentes en paralelo **multiplican** ese tiempo y la RAM. Con Ollama en CPU, dos modelos
  cargados a la vez compiten por memoria. Esto no prohíbe esos módulos, pero los hace opcionales y
  de uso puntual, nunca el camino por defecto.
- **Una réplica, SQLite por defecto:** colas en memoria valen; un orquestador distribuido no.
- **Frontend sin framework:** un «Workflow Builder» visual es caro de construir y mantener aquí.

## 7. Estrategia recomendada

La especificación tiene unos 80 módulos. Construirlos todos crearía un producto que nadie usa entero
y que el equipo no puede mantener. Recomendación: avanzar por **valor demostrable sobre lo que ya
existe**, con este orden (detalle en `MASTER_ROADMAP.md`):

1. Completar la observación que ya existe en el panel Operaciones: modelos cargados en Ollama
   (`/api/ps`) y generaciones en curso frente al límite. Después, registro de modelos con
   capacidades. Sin esto, cualquier «router adaptativo» decide a ciegas.
2. Router con políticas explícitas (local only, rápido, calidad) usando esos datos.
3. Tareas persistentes (usando la tabla `tasks` reservada o retirándola) y dar interfaz al
   planificador existente.
4. Crítico y verificación de fidelidad **opcionales**, activados por el usuario por petición.
5. Memoria explícita (lo que el usuario guarda y edita), no automática.
6. Cualquier ejecución de acciones: solo tras la decisión **NEEDS_HUMAN** del punto 5.
