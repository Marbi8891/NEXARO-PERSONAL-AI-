# NEXARO — M0 Repository Audit (TECHNICAL_AUDIT)

| Campo | Valor |
|---|---|
| Repositorio | `Marbi8891/nexaro-personal-ai-` |
| Rama auditada | `main` |
| Commit HEAD | `3408380eed2ef7d40101b1346828ab3fb273cb37` (2026-12-13 16:44, merge PR #142) |
| Fecha | 2026-12-13 |
| Alcance | M0 únicamente. No se ha modificado código ni creado ramas. |
| Ubicación | `docs/enterprise/TECHNICAL_AUDIT.md` (rama `feat/enterprise-m1-architecture-contracts`) |

Convenciones: **VERIFIED** = comprobado en código o ejecutando; **UNKNOWN** = no se ha podido comprobar; **ASSUMPTION** = supuesto explícito; **NEEDS_HUMAN** = decisión tuya antes de seguir.

---

## 0. Resumen ejecutivo (sin cojín)

1. **Lo que existe es sólido, pero no es una plataforma de agentes.** Los "agentes" de `main` son **perfiles de prompt** (persona + reglas + lista de herramientas permitidas + modelo). No hay bucle de herramientas dirigido por el modelo, ni orquestador, ni motor de tareas, ni memoria de agente, ni supervisor. La distancia hasta "L4 Advanced multiagente" no es una evolución incremental pequeña: es el 80 % del trabajo.
2. **El runtime es SQLite de un solo nodo.** Las migraciones PostgreSQL existen solo para validar paridad de esquema en tests; ningún módulo de producción habla con PostgreSQL. Todo el código usa `sqlite3.Connection` directamente. "Enterprise SaaS multi-instancia" exige resolver esto primero, y es la decisión más cara del roadmap → **NEEDS_HUMAN**.
3. **El runtime de agentes (APEX M1–M3) es de nivel alto en seguridad**: aprobaciones ligadas al digest exacto de la operación, consumo atómico de un solo uso, ejecutor sin red con Landlock, `SO_PEERCRED`, uid separado y atestación al arrancar. Es la pieza a reutilizar sin tocar.
4. **Pero está acotado por usuario + proyecto, no por organización**, y quien pide la aprobación es quien la decide (auto-aprobación). Para enterprise falta separación de funciones.
5. **Deuda de integración grave**: 105 cabezas de PR no integradas en `main`, 75 con conflicto contra `main`. **Cuatro PR reclaman la migración 0026** y otras dos reclaman números ya ocupados (0024, 0025). El runner exige versiones 1..N contiguas con checksum: si alguna de esas se aplica en tu base local y luego se renumera, el arranque falla.
6. **Realismo de hardware**: el despliegue documentado es local (ThinkPad T480, Ollama, modelo por defecto `qwen2.5:3b`). Un coordinador L4 que planifica, delega y usa herramientas con fiabilidad no es viable con un modelo de 3B en CPU. La arquitectura puede diseñarse para L4; la operación real con modelos locales pequeños debería quedarse en L2–L3 salvo evidencia de evaluación.
7. **Calidad de base verificada**: 1667 tests Python pasan, Ruff y Mypy limpios, Rust (tests + clippy) limpio, 69 comprobaciones E2E de frontend OK, `pip-audit` sin vulnerabilidades.

---

## 1. Estado real del repositorio

### 1.1 Ramas y commits

| Dato | Valor | Estado |
|---|---|---|
| Rama por defecto | `main` | VERIFIED |
| HEAD | `3408380` | VERIFIED |
| Ramas remotas | 180 (63 con último commit en nov., 117 en dic.) | VERIFIED |
| Ramas ancestro de `main` | 69 (las fusionadas por squash no se detectan así) | VERIFIED |
| Ramas `backup/macbook`, `backup/thinkpad` | 0 commits por delante de `main` → borrables | VERIFIED |
| Rama de trabajo actual ≠ main | No aplica: se ha auditado `main` | — |

### 1.2 Tamaño por área (archivos versionados; líneas de `.py/.rs/.js/.ts`)

| Área | Archivos | Líneas de código |
|---|---|---|
| `apps/api` | 55 | 10 243 |
| `products` | 49 | 9 812 |
| `packages` | 109 | 7 135 |
| `frontend` | 74 | 10 291 |
| `crates` + `bindings` | 14 | 1 539 |
| `tests` | 151 | 23 909 |
| `docs` | 162 | (Markdown) |

Ratio tests/código ≈ 0,62. Es alto y es un activo real.

### 1.3 Stack verificado

- Python 3.12 en CI (local auditado con 3.13), FastAPI 0.160, Starlette 1.10, Pydantic Settings, argon2, `cryptography`, `webauthn`.
- Persistencia de runtime: **SQLite con WAL** (`nexaro_core/database/connection.py`). PostgreSQL solo en tests (`pgserver`, `psycopg` en `requirements/dev.txt`).
- IA: `ai_gateway` con proveedores Ollama (activo), Bedrock y SageMaker (desactivados por compose a propósito).
- Rust: 3 crates (`nexaro-router`, `nexaro-breaker`, `nexaro-contracts`) + binding PyO3 `python-breaker`.
- Frontend: HTML/CSS/ES Modules sin framework.
- Docker Compose: `backend` (solo loopback, read-only, `cap_drop: ALL`), `executor` (perfil `agents`), `controller` (perfil `control`), `ollama` (perfil opcional).
- CI: `ci.yml` (Rust, Ruff, Mypy, pytest+cov, E2E frontend, pip-audit, Bandit, SBOM CycloneDX, Terraform fmt, docker build) y `rust-python-breaker.yml`.

### 1.4 Resultado de la validación ejecutada en esta auditoría

| Comprobación | Resultado | Notas |
|---|---|---|
| `ruff check .` | OK | VERIFIED |
| `ruff format --check .` | OK (436 archivos) | VERIFIED |
| `mypy packages products apps` | OK (162 archivos) | VERIFIED |
| `pytest` | **1667 passed, 40 skipped** (3 min 33 s) | VERIFIED |
| `cargo test --workspace --all-targets` | OK (15 tests) | VERIFIED |
| `cargo clippy -D warnings` | OK | VERIFIED |
| `tests/frontend/run.sh` (jsdom contra API real) | 69 comprobaciones OK | VERIFIED |
| `bandit` (medium/medium) | Sin hallazgos (2 avisos de `nosec` sin efecto en `service.py:802,815`) | VERIFIED |
| `pip-audit` base + aws | Sin vulnerabilidades conocidas | VERIFIED |

**No verificado (UNKNOWN):**
- Tests de esquema PostgreSQL: `pgserver==0.1.4` no instala en Python 3.13 → se saltan localmente. En CI (3.12) se fuerzan con `NEXARO_REQUIRE_POSTGRES`.
- Tests que necesitan Docker, PowerShell 7 o Terraform (40 skips).
- `docker build` y la atestación real del ejecutor dentro del contenedor.
- Tests de navegador real (`BROWSER=1`).
- **Estado abierto/cerrado de las PR**: la API de GitHub no estaba autorizada en esta sesión. Se han analizado las cabezas `refs/pull/*/head` por git; ver §4.

---

## 2. Inventario de agentes existentes

| Tipo | Dónde | Qué es realmente | Ámbito |
|---|---|---|---|
| Agentes predefinidos (7) | `products/personal_ai/agents.py` | Perfiles fijos: `general`, `developer`, `security`, `research`, `productivity`, `data`, `tutor`. Reglas de prompt + herramientas permitidas + tope de salida. | Global |
| Agentes personales | `products/personal_ai/custom_agents.py`, tabla `user_agents` (0010) | Heredan de un agente base; solo pueden **quitar** herramientas, nunca añadir. Instrucciones propias, modelo preferido. Máx. 50/usuario. | Usuario |
| Agentes de organización | `products/personal_ai/org_agents.py`, tabla `agents` (0002 + 0011) | Mismos campos que los personales; permisos `agents:manage` / `agents:run`. Máx. 100/org. | Organización |
| "Agentes de experiencia" | ADR-0031 | Atribución por experiencia (chat, writing, datalab) en el gateway. No son agentes ejecutables. | — |
| Planificador APEX | `products/reasoning/planner.py` | Planificador **determinista por reglas**, sin modelo, sin efectos, `autonomy: read-only`. | — |

**Herramientas registradas hoy:** una (`documents` → permiso `documents:read`), con política fail-closed (`permission_for_tool`). La ejecuta el backend como recuperación de documentos opcional en el chat; **el modelo no decide llamar herramientas**. `CompletionRequest` no tiene campo `tools`.

**Conclusión:** existe un buen embrión de *Agent Registry* (tres ámbitos, herencia restrictiva de herramientas, permisos por organización), pero no de agentes autónomos.

---

## 3. Auditoría del Agent Runtime (`products/agent_runtime/`)

### 3.1 Componentes

| Componente | Archivo | Función | Valoración |
|---|---|---|---|
| Workspaces (M1) | `workspaces.py` (384 l.) | Directorio por `sha256(usuario\0proyecto)`, recorrido con `O_NOFOLLOW` y `dir_fd`, escrituras atómicas 0600, cuotas de bytes/archivos. | Excelente. Protección real contra path traversal y symlinks. |
| Aprobaciones (M2) | `approvals.py` (240 l.), migración 0023 | Digest SHA-256 de `(id, usuario, proyecto, herramienta, operación, params canónicos)`; `consume` atómico de un solo uso con `compare_digest`; caducidad; trigger que impide cambiar la operación aprobada. | Excelente. Es exactamente "aprobación asociada a la operación exacta". |
| Operaciones tipadas (M3) | `operations.py` (53 l.) | El cliente elige `python.run` o `python.unittest`; el servidor construye el `argv`. Sin comandos libres. | Correcto, pero solo 2 operaciones y 1 herramienta (`python`). |
| Ejecutor aislado (M3) | `executor.py`, `process.py`, `executor_client.py` | Contenedor sin red, uid 10002, raíz read-only, Landlock por ejecución, rlimits, kill del grupo, salida acotada, `SO_PEERCRED`, atestación al arrancar sin modo degradado. | Muy bueno. Atiende **una petición cada vez** (decisión consciente para el T480). |
| API | `routers/agent_approvals.py`, `agent_executions.py`, `agent_workspaces.py` | Desactivado por defecto (`AGENT_EXECUTION_ENABLED=false` → 404). Auditoría sin argumentos ni salida. | Correcto. |
| UI | — | **No existe en `main`.** La PR #139 la añade y tiene conflicto. | Gap. |

### 3.2 Hallazgos

| ID | Hallazgo | Severidad | Evidencia |
|---|---|---|---|
| AR-1 | El runtime está acotado por **usuario + proyecto**; `projects` no tiene `organization_id` (solo `document_organization_id` opcional). No hay aislamiento multitenant en el runtime de agentes. | Alta para enterprise | `sqlite/0014_projects.sql`, `0023_agent_approvals.sql` |
| AR-2 | **Auto-aprobación**: `decide` exige `requester_user_id = user_id`. Quien pide la ejecución es quien la aprueba. Válido para uso personal; no hay separación de funciones ni aprobación por rol. | Alta para enterprise | `approvals.decide` |
| AR-3 | La aprobación la **solicita el cliente** (`POST /projects/{id}/approvals`), no un agente. No existe todavía un actor "agente" que proponga operaciones. | Media (diseño) | `routers/agent_approvals.py:62` |
| AR-4 | La aprobación se consume antes de ejecutar y "se gasta aunque falle el ejecutor". Correcto para efectos inciertos; el futuro Task Engine debe respetar esta semántica (no reintentar automáticamente). | Info | `agent_executions.py` |
| AR-5 | Ejecutor serial (1 conexión cada vez). Con varios agentes en paralelo será el cuello de botella. | Media (escala) | `serve_forever` |
| AR-6 | Allowlist de programas = `{"python3"}`. Cualquier herramienta nueva necesita ampliar esto con cuidado. | Info | `ExecutorConfig` |

### 3.3 Componentes que el prompt de partida da por existentes y **no existen** en `main`

| Nombre en el prompt | Realidad en el código |
|---|---|
| Agent Router | No existe. Hay un **router de modelos** (`ai_gateway/router.py`), no de agentes. |
| Agent Context Manager | No existe como módulo. El contexto lo arma `personal_ai/service.py` (971 líneas). |
| Agent Operations | Existe (`operations.py`), mínimo. |
| Agent Approvals | Existe y es sólido. |
| Agent Executor | Existe y es sólido. |
| Workspaces | Existe. |
| Organization Agents | Existe (perfiles). |
| AI Gateway | Existe y es maduro (breaker, fallback, presupuesto de nube, métricas). |
| Rust Router | Existe como **implementación paralela** verificada por tests diferenciales y fuzz; **no se usa en runtime**. |
| Circuit Breaker | Python en uso; el de Rust es opt-in y **no está cableado** en `nexaro_api/gateway.py`. |
| Control Center | Existe (`products/control_center`, `routers/control.py`). |
| Memory Core | **No existe.** Solo un documento de arquitectura en la PR #157 (sin integrar). |
| Audit System | Existe: append-only con triggers, redacción de claves sensibles, **sin `organization_id`**. |

---

## 4. Auditoría de las PR

**Limitación:** sin acceso a la API de GitHub en esta sesión no se ha podido distinguir PR abiertas de cerradas sin fusionar. Se han analizado las 169 cabezas `refs/pull/N/head`:

- **105** no son ancestro de `main` (incluye cerradas y fusionadas por squash, que no se distinguen por ancestría).
- **75** de esas tienen conflicto con `main` (`git merge-tree`).

### 4.1 PR relevantes para agentes, APEX, Memory y ejecución

| PR | Rama | Contenido | Delante / detrás de main | Conflicto | Recomendación |
|---|---|---|---|---|---|
| #131 | `feat/apex-core-01-workspace-isolation` | Añade **otro resolver de workspaces** (75 l.) en `workspaces.py` | 2 / 107 | Sí | **Cerrar**: duplica M1 ya integrado. Rescatar solo tests que no estén cubiertos. |
| #130 | `feat/apex-core-01-baseline-audit` | Documento de reconciliación de seguridad del runtime | 2 / 107 | No | Revisar y fusionar si sigue vigente. |
| #139 | `feat/agent-runtime-ui` | UI de workspace + ejecución aprobada (APEX M7) | 1 / 69 | Sí | Rebase y fusionar **antes** de M8: es la base natural del Command Center. |
| #120 | `docs/apex-os-architecture-v1` | Decisión de plataforma APEX OS (318 l. de docs) | 2 / 154 | No | Leer antes de M1: puede contradecir este plan. |
| #157 | `feature/nexaro-memory-architecture-v1` | Arquitectura de memoria v1 (solo docs) | 1 / 43 | No | Fuente para el diseño de memoria de agentes en M1. |
| #160 | `feat/nexaro-multi-ai-council-1.0` | `ai_gateway/council.py`, `learning.py`, router nuevo, migración **0024** | 14 / 59 | Sí | Bloqueada: **0024 ya está ocupada** (`0024_control_center`). Es el precedente más cercano a "varios modelos colaborando": evaluar antes de diseñar el orquestador. |
| #116 | `feat/rust-router-shadow-gateway` | Shadow del router Rust en el gateway | 53 / 154 | Sí | Decidir si el router Rust va a runtime o se queda como oráculo de tests (§6). |
| #105 | `docs/rust-breaker-adapter-design` | Diseño del adaptador del breaker Rust | 1 / 157 | Sí | Igual que #116. |
| #175 | `fix/cloud-budget-atomic-reservations` | Reservas atómicas de presupuesto de nube, migración **0026** | 18 / 10 | No | Muy relevante para *Execution Budgets*. Fusionar pronto, pero ver §5.1. |
| (rama) | `docs/agent-orchestration-evaluation-decision` | ADR-0046 "LangGraph + Promptfoo integration boundaries" | — | — | **Contradice** la regla "no migrar a LangGraph sin evaluación". Leer y cerrar o convertir en evaluación formal. |
| #6, #7 | `claude/coding-agent-hardening`, `claude/prompt-library-id-xss` | Endurecimiento del coding agent / XSS en IDs | 15 / 456 y 63 / 455 | Sí | Muy obsoletas. Comprobar si sus fixes ya están en main; si no, rehacer sobre main y cerrar. |

### 4.2 Otras PR recientes con impacto en el esquema

| PR | Migración | ADR |
|---|---|---|
| #144, #145, #146 (cadena PLD) | `0026_api_key_integration` | 0054, 0055 |
| #163 | `0026_message_feedback` | 0057, 0058 |
| #164 | — | 0058 |
| #166 | `0025_prompt_packs` (ocupada) | — |
| #167 | `0026_prompt_packs` | — |
| #175 | `0026_cloud_budget_reservations` | — |

---

## 5. Dependencias y conflictos

### 5.1 Colisión de migraciones (riesgo ALTO)

- **Cuatro líneas de trabajo reclaman `0026`**: #144/#145/#146, #163, #167, #175.
- #160 reclama `0024` (ocupada por `control_center`) y #166 `0025` (ocupada por `iam`).
- `run_migrations` exige versiones `1..N` sin huecos y verifica el checksum de las aplicadas. Si una de estas ramas se ejecuta contra tu base local (p. ej. probando la PR), la base queda con una `0026` que luego no coincidirá con la que se fusione → **el backend no arranca** ("La migración 26 aplicada fue modificada").
- Recomendación: un registro de reserva de números (`docs/decisions/` ya sufre lo mismo con los ADR) y un orden de fusión explícito. Hasta entonces, no probar esas ramas contra `/data/nexaro.db` real.

### 5.2 Colisión de ADR

En `main` faltan 0041, 0043–0046, 0048, 0054, 0055, 0057; varias PR reclaman los mismos números (0054, 0055, 0057, 0058). La PR #164 ya documenta una renumeración por este motivo.

### 5.3 Dependencias Python

- Sin vulnerabilidades (`pip-audit`).
- Dependabot tiene 7 PR de versiones pendientes (#50–#55, #140). #140 sube la imagen a `python:3.13-slim`; existe otra rama Dependabot a `3.15-slim`. CI está en 3.12 y `pgserver==0.1.4` no instala en 3.13 → **subir la imagen a 3.13 sin resolver `pgserver` deja la validación PostgreSQL sin ejecutar en local**.
- Duplicadas: no se han encontrado paquetes duplicados entre `requirements/*.txt`. Lo duplicado es **lógica**: router de modelos en Python y en Rust, breaker en Python y en Rust.

### 5.4 Docker

- Compose bien endurecido (read-only, `cap_drop: ALL`, `no-new-privileges`, límites, solo loopback). La nube está desactivada a propósito (no se pasan `AI_ALLOW_CLOUD`/`BEDROCK_*`).
- Los workspaces de agentes **no entran en la copia de seguridad** (`backup_nexaro.ps1` solo copia la BD), documentado en compose. Para un Task Engine con artefactos persistentes esto debe resolverse.

---

## 6. Vulnerabilidades y riesgos identificados

| ID | Riesgo | Severidad | Detalle | Mitigación propuesta |
|---|---|---|---|---|
| R-1 | Runtime solo SQLite | **Alta** (bloqueante enterprise) | Un único escritor, un único nodo. Todos los servicios reciben `sqlite3.Connection`. | ADR de persistencia antes de M2 (ver §9). |
| R-2 | Colisión de migraciones 0024/0025/0026 | **Alta** | §5.1 | Reserva de números + orden de fusión. |
| R-3 | Runtime de agentes sin `organization_id` | Alta | AR-1 | Añadir el ámbito org al modelo de tareas/ejecuciones; no tocar M1–M3, envolverlos. |
| R-4 | Auto-aprobación | Alta (enterprise) / Baja (personal) | AR-2 | Políticas de aprobación por rol (`approver_role`, cuatro ojos para riesgo alto). |
| R-5 | Auditoría sin `organization_id` | Media | Imposible filtrar auditoría por tenant sin joins frágiles. | Migración aditiva (columna nullable + índice). |
| R-6 | Rate limiting en memoria | Media (solo multiinstancia) | Documentado en ADR-0003. | Solo al introducir varias réplicas. No antes. |
| R-7 | Prompt injection: detector determinista (SENTINEL) | Media | Reglas de alta precisión, no exhaustivo. Correctamente **no** es la barrera de autorización. | Con herramientas dirigidas por el modelo, tratar toda salida de herramienta como no confiable y marcarla en el contexto. |
| R-8 | Ejecutor serial | Media (escala) | AR-5 | Pool acotado de ejecutores cuando haya carga real medida. |
| R-9 | Modelo local de 3B para autonomía | **Alta (viabilidad)** | `qwen2.5:3b` por defecto; T480. Tool-calling y planificación fiables no están demostrados. | Gate de evaluación por nivel de autonomía (ver §8, L4). |
| R-10 | Deriva de documentación | Media | `docs/APEX/IMPLEMENTATION_STATUS.md` dice "A2, A4-A13 Planned" mientras M1–M3 están en `main`; dos nomenclaturas (A-x / M-x). La regla del prompt "no confiar en README/ADR" está justificada. | Unificar nomenclatura y generar el estado desde tests. |
| R-11 | Implementaciones Rust paralelas no usadas en runtime | Baja-Media | Coste de mantener dos routers con paridad. | DECISION REVIEW: o se integra con un caso de rendimiento medido, o se congela como oráculo de tests. |
| R-12 | `personal_ai/service.py` de 971 líneas | Baja-Media | Concentra contexto, chat y documentos. El orquestador no debe crecer dentro. | Extraer solo lo necesario cuando M3 lo exija. |
| R-13 | 180 ramas, 105 PR no integradas | Media | Coste cognitivo y riesgo de fusionar trabajo obsoleto. | Triage (§10, P0). |

**Controles ya presentes (no hay que reinventarlos):** SSRF con resolución fijada a IP pública y sin redirecciones (`career/fetch.py`), path traversal (`workspaces.py`), MFA TOTP + passkeys + recuperación (IAM, ADR-0056), sesiones con reautenticación, RBAC por organización (`check_org_permission`), API keys con scopes, redacción en auditoría, auditoría append-only con triggers, límites de concurrencia de chat, aislamiento de tenant con FK compuestas `(id, organization_id)` en las tablas de plataforma.

---

## 7. Funcionalidades reutilizables (mapa contra los módulos objetivo)

| Módulo objetivo | Base reutilizable | Qué falta |
|---|---|---|
| A. Agent Registry | Tabla `agents` (org) + `user_agents` + `AGENTS` predefinidos; herencia restrictiva de herramientas; permisos `agents:manage/run` | `version`, `role`, `capabilities`, `autonomy_level`, `execution_limits`, `permissions`; versionado inmutable; borrado con retención |
| B. Orchestrator | `reasoning/planner.py` (determinista); `council.py` de PR #160 como referencia | Todo el motor: descomposición, delegación, mensajería tipada, checkpoints |
| C. Task Engine | **Tablas reservadas `agent_runs` y `tasks`** ya en 0002, con FK compuestas por organización y tests de aislamiento (`test_reserved_tables.py`, `test_tenant_isolation.py`) | Estados del prompt (PENDING…CANCELLED), idempotencia, leases, deadlines, historial |
| D. Autonomy Engine | Aprobaciones M2 (operación exacta), `ai_gateway/policy.py` (nube y presupuesto), límites del ejecutor | Policy Engine unificado, niveles L1–L4, budgets por tarea, emergency stop |
| E. Tool Registry | `TOOL_PERMISSIONS` + `permission_for_tool` (fail-closed); `operations.py` (operaciones tipadas) | Contratos de entrada/salida, clasificación de riesgo, timeouts, adaptador MCP |
| F. Supervisor | Ninguna directa | Todo; debe ser un agente más del registro, sin permisos implícitos |
| Command Center | `frontend/js/views/control.js`, `agents.js`, PR #139 | Vistas de tareas, ejecuciones, aprobaciones, budgets |
| Observabilidad | `ai_gateway/usage.py`, `InferenceMetrics` (TTFT, tokens, tok/s), `nexaro_core/observability`, `metric_samples` | Métricas por tarea/agente, coste por tarea, trazas correlacionadas |
| Seguridad | IAM completo, auditoría, SENTINEL, executor | `organization_id` en runtime y auditoría, aprobación por rol |

---

## 8. Arquitectura objetivo

### 8.1 Principio rector

**Monolito modular, mismo proceso, mismo almacenamiento.** El orquestador y el Task Engine viven en `products/agent_runtime/` y reutilizan approvals, operations, executor y gateway. Sin broker de mensajes, sin LangGraph, sin servicios nuevos hasta que una medición lo justifique.

```mermaid
flowchart TB
    subgraph Client["Frontend (ES Modules)"]
        CC[Command Center<br/>control.js / agents.js / project-workspace.js]
    end

    subgraph API["FastAPI — apps/api/nexaro_api"]
        R1[routers/agents · org_agents]
        R2[routers/agent_tasks — NUEVO]
        R3[routers/agent_approvals · agent_executions]
        DEPS[deps: sesión, Origin, RBAC org, scopes]
    end

    subgraph Runtime["products/agent_runtime"]
        REG[Agent Registry<br/>sobre agents + user_agents]
        ORCH[Orchestrator<br/>planificar · delegar · agregar]
        TASK[Task Engine<br/>sobre agent_runs + tasks]
        POL[Policy Engine<br/>autonomía · budgets · riesgo]
        TOOLS[Tool Registry<br/>contratos · riesgo · MCP adapter]
        SUP[Supervisor<br/>agente sin permisos implícitos]
        APR[Approvals M2<br/>digest de operación exacta]
        OPS[Operations M3]
    end

    subgraph Core["packages"]
        GW[AI Gateway<br/>router · breaker · fallback · budget]
        AUD[Audit append-only]
        IAM[IAM · Organizations · RBAC]
        DB[(SQLite hoy<br/>PostgreSQL: decisión M1)]
    end

    EXEC[[Executor aislado<br/>sin red · Landlock · uid 10002]]
    OLL[(Ollama local)]

    CC --> R1 & R2 & R3
    R1 & R2 & R3 --> DEPS
    R2 --> ORCH
    ORCH --> TASK & REG & POL & SUP
    ORCH -->|inferencia| GW --> OLL
    TASK --> TOOLS
    TOOLS --> POL
    POL -->|riesgo ≥ umbral| APR
    TOOLS --> OPS -->|socket Unix| EXEC
    TASK & APR & POL --> AUD
    TASK & REG & APR --> DB
    DEPS --> IAM
```

### 8.2 Secuencia de una tarea con herramienta sensible

```mermaid
sequenceDiagram
    autonumber
    actor U as Usuario
    participant API as API
    participant O as Orchestrator
    participant T as Task Engine
    participant P as Policy Engine
    participant G as AI Gateway
    participant TR as Tool Registry
    participant A as Approvals (M2)
    participant X as Executor

    U->>API: POST /orgs/{org}/tasks (objetivo, agente, idempotency_key)
    API->>T: crear tarea PENDING (org, usuario, budget)
    T-->>O: tarea lista
    O->>G: planificar (contexto mínimo, sin secretos)
    G-->>O: plan propuesto (NO es una autorización)
    O->>P: validar plan contra autonomía, herramientas y budget
    P-->>O: pasos permitidos / pasos que requieren aprobación
    O->>TR: invocar tool(params validados por contrato)
    TR->>P: clasificar riesgo
    alt riesgo alto o nivel < L3
        P->>A: request_approval(operación exacta)
        T-->>T: WAITING
        U->>API: decidir aprobación (rol aprobador)
        API->>A: decide
    end
    TR->>A: consume(operación exacta) — atómico, un solo uso
    TR->>X: run(argv construido por el servidor)
    X-->>TR: resultado acotado
    TR-->>O: salida marcada como NO confiable
    O->>T: checkpoint + COMPLETED / FAILED
    T->>API: auditoría (sin prompts ni salidas completas)
```

### 8.3 Comunicación entre agentes

```mermaid
flowchart LR
    C[Coordinador] -- "TaskMessage v1<br/>(task_id, from, to, intent, payload, schema_version)" --> BUS[(Tabla agent_messages<br/>append-only)]
    BUS --> W1[Agente trabajador A]
    BUS --> W2[Agente trabajador B]
    W1 -- "ResultMessage v1<br/>(evidencias, estado)" --> BUS
    W2 -- ResultMessage v1 --> BUS
    BUS --> S[Supervisor]
    S -- "ReviewMessage v1<br/>(aceptar · rehacer · escalar)" --> BUS
    S -. "nunca escribe en el estado de otro agente" .-x W1
```

Los mensajes son filas inmutables validadas por esquema versionado (Pydantic en Python, y si aporta valor, el crate `nexaro-contracts` como fuente de verdad compartida). Ningún agente lee ni escribe el estado interno de otro: solo publica mensajes que el Orchestrator enruta.

### 8.4 Niveles de autonomía (propuesta inicial, se cierra en M1 / M5)

| Nivel | Qué hace el sistema | Aprobación humana | Requisito para activarlo |
|---|---|---|---|
| L1 Advisory | Propone planes y pasos | Ninguna ejecución | Disponible ya (planner) |
| L2 Assisted | Ejecuta herramientas de lectura; propone escrituras | Toda escritura/ejecución | Tool Registry con clasificación |
| L3 Controlled Auto | Ejecuta automáticamente operaciones de riesgo bajo dentro del budget | Riesgo medio/alto | Policy Engine + budgets + emergency stop |
| L4 Advanced | Coordinador delega a varios agentes dentro de una política pre-autorizada | Riesgo alto y todo lo no cubierto por la política | **Gate de evaluación**: tasa de éxito mínima medida con el modelo real en un conjunto de tareas de referencia |

Invariantes en todos los niveles: la autonomía no modifica sus propios permisos; la salida del modelo nunca es autorización; nada con efecto externo incierto se reintenta automáticamente.

---

## 9. Plan de implementación por fases

Formato reducido por fase; el detalle de 10 puntos por fase se produce al empezar cada una.

| Fase | Objetivo | Reutiliza | Nuevo | Migración | Riesgo principal | Criterio de aceptación |
|---|---|---|---|---|---|---|
| **M1** Architecture & Contracts | ADR de persistencia, contratos v1 (Task, Message, ToolContract, Policy), resolver colisiones de migración | ADRs, `nexaro-contracts` | `docs/enterprise/*`, `products/agent_runtime/contracts.py` | Ninguna | Decidir PostgreSQL sin medir | ADRs aprobados por ti; contratos con tests de esquema |
| **M2** Agent Registry | Campos enterprise y versionado sobre `agents`/`user_agents` | `org_agents.py`, `custom_agents.py` | `registry.py` | Aditiva (columnas + `agent_versions`) | Romper agentes existentes | Todos los tests actuales pasan; agente versionado inmutable |
| **M3** Orchestrator | Plan → pasos → delegación con mensajes tipados | planner, gateway | `orchestrator.py`, `agent_messages` | Aditiva | Crecer dentro de `service.py` | Flujo de 2 agentes con modelo falso, determinista en tests |
| **M4** Task Engine | Estados, idempotencia, leases, deadlines, recuperación | `agent_runs`, `tasks` reservadas | `tasks.py` | Aditiva (ampliar CHECK de estados vía tabla nueva si hace falta) | Reintentos con efectos | Reinicio a mitad de tarea recupera sin repetir efectos |
| **M5** Autonomy Engine | Policy Engine, L1–L4, budgets, emergency stop | approvals, `policy.py`, PR #175 | `policy.py` (runtime) | Aditiva | Autoaprobación | Ninguna ruta permite elevar permisos; stop corta en < 1 s |
| **M6** Tool Registry + MCP | Contratos, riesgo, timeouts; adaptador MCP sobre el mismo registro | `TOOL_PERMISSIONS`, `operations.py` | `tools/` | Aditiva | Segunda vía de permisos | MCP pasa por el mismo `permission_for_tool` |
| **M7** Supervisor | Revisión de plan y resultado | Registry, mensajes | `supervisor.py` | Ninguna | Permisos implícitos | Supervisor sin herramientas de escritura |
| **M8** Command Center | Vistas de agentes, tareas, aprobaciones, budgets | `control.js`, PR #139 | vistas ES Modules | Ninguna | Introducir framework | E2E jsdom + axe |
| **M9** Security Hardening | Org en runtime y auditoría, aprobación por rol, red-team | IAM, SENTINEL | — | Aditiva | — | Tests de aislamiento entre orgs en todas las tablas nuevas |
| **M10** Performance | Pool de ejecutores, PostgreSQL si M1 lo decidió, rate limit distribuido | — | — | Según ADR | Complejidad prematura | Mejora medida con benchmark |
| **M11** Release Candidate | Checklist, SBOM, runbooks | `RELEASE_CHECKLIST_V1.md` | — | — | — | CI verde completo sin skips en CI |

**Ruta crítica realista:** M1 → M2 → M4 → M6 → M3 → M5 → M7. El Task Engine y el Tool Registry deben existir antes del Orchestrator: orquestar sin tareas persistentes ni herramientas contratadas produce un prototipo que luego hay que reescribir.

---

## 10. Cambios recomendados, ordenados por prioridad

### P0 — antes de empezar M1

1. **Triage de PR y ramas.** Con acceso a la API (o desde la web), listar las PR realmente abiertas y cerrar las obsoletas: #6, #7, #131 (duplicado), las ramas `backup/*` sin delta. Objetivo: < 20 PR abiertas con dueño y orden.
2. **Registro de números de migración y ADR.** Asignar 0026, 0027… a #175, #163, #167 y la cadena PLD en un orden explícito; renumerar #160 y #166. No probar esas ramas contra la base real.
3. **NEEDS_HUMAN — ADR de persistencia.** Opciones:
   - **A. SQLite + diseño "Postgres-ready"** (contratos de repositorio, sin SQL específico nuevo). Coste bajo, mantiene 1 nodo. Enterprise multi-instancia aplazado.
   - **B. PostgreSQL como runtime** ya en M2. Coste alto: todos los servicios usan `sqlite3` directamente; las migraciones PG existen pero hay que crear la capa de acceso y duplicar tests.
   - **C. Híbrido**: tablas nuevas del runtime de agentes (registry, tasks, messages) detrás de un repositorio con dos implementaciones; el resto se queda en SQLite.
   - **Recomendación: A** mientras el despliegue real sea un T480 con Tailscale; pasar a B solo cuando exista un segundo nodo o cliente real que lo exija. "Complexity must be earned."
4. **NEEDS_HUMAN — alcance real de "Enterprise".** Hoy el producto es un asistente personal local con organizaciones. Confirmar si el objetivo es (a) vender a terceros como SaaS, o (b) arquitectura enterprise para uso propio/portfolio. Cambia la prioridad de multi-instancia, facturación y cumplimiento.

### P1 — M1

5. Unificar nomenclatura APEX (A-x vs M-x) y corregir `docs/APEX/IMPLEMENTATION_STATUS.md`.
6. Resolver el destino del router y breaker Rust (DECISION REVIEW: integrar con benchmark o congelar como oráculo).
7. Leer y reconciliar #120 (APEX OS), #157 (Memory) y la rama del ADR-0046 (LangGraph) con este plan; cerrar lo que contradiga las reglas.
8. Contratos v1 de Task, AgentMessage, ToolContract y Policy, con tests de esquema.

### P2 — M2–M5

9. Añadir `organization_id` al runtime de agentes (envolviendo M1–M3, sin reescribirlos) y a `audit_events`.
10. Aprobación por rol y cuatro ojos para riesgo alto.
11. Fusionar #175 (reservas atómicas de presupuesto) como base de *Execution Budgets*.
12. Rebase y fusión de #139 (UI de ejecución) como semilla del Command Center.
13. Definir el **gate de evaluación de L4** con el modelo local real antes de activar ese nivel.

### P3 — M6 en adelante

14. Pool acotado de ejecutores cuando haya carga medida.
15. Rate limiting distribuido solo con varias réplicas.
16. Incluir los workspaces en la copia de seguridad.

---

## Anexo A — Evidencias de ejecución

```
ruff check .                       -> All checks passed!
ruff format --check .              -> 436 files already formatted
mypy packages products apps        -> Success: no issues found in 162 source files
pytest                             -> 1667 passed, 40 skipped, 5 subtests passed in 212.82s
cargo test --workspace --all-targets -> 3 + 7 + 5 passed, 0 failed
cargo clippy -- -D warnings        -> Finished (sin avisos)
tests/frontend/run.sh              -> 69 comprobaciones OK
bandit -r apps packages products   -> sin hallazgos medium/medium
pip-audit base + aws               -> No known vulnerabilities found
PR heads (refs/pull/*/head)        -> 169 total; 105 no ancestro de main; 75 con conflicto
```

Entorno: Linux, Python 3.13.18 (CI usa 3.12), `pgserver` excluido por no instalar en 3.13.
