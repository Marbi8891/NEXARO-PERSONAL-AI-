# Roadmap de implementación

- **Estado:** M0 y M1 entregados en la rama `feat/enterprise-m1-architecture-contracts`. Cada fase
  siguiente empieza solo con autorización del propietario.
- **Fecha:** 2026-12-13

## Orden de ejecución

Los números de fase se conservan del encargo original, pero el **orden** sigue las dependencias reales:
orquestar sin ejecuciones persistentes ni herramientas con contrato produce un prototipo que luego hay
que reescribir.

```mermaid
flowchart LR
    M0[M0 Auditoría ✔] --> M1[M1 Contratos ✔]
    M1 --> P0{{"Grupo A del triaje ✔<br/>(#177, 0026-0030)"}}
    P0 --> M2[M2 Registry]
    M2 --> M4[M4 Task Engine]
    M4 --> M6[M6 Tools + MCP]
    M6 --> F1[F1 Fábrica: AUDIT]
    F1 --> M3[M3 Orchestrator ✔]
    M3 --> F2[F2 Fábrica: AUDIT + IA]
    F2 --> M5[M5 Autonomy]
    M5 --> F3[F3 Fábrica: EVOLVE]
    F3 --> M7[M7 Supervisor]
    M7 --> M8[M8 Command Center]
    M8 --> M9[M9 Hardening]
    M9 --> M10[M10 Rendimiento]
    M10 --> M11[M11 RC]
```

**Previo a M2:** hecho.

- ADR-EAP-001 aceptada (SQLite preparado para PostgreSQL).
- Grupo A de [PR_TRIAGE.md](PR_TRIAGE.md) integrado en `main` con la PR #177.
- La cadena PLD (#143 → #144) llegó después con la **0031**.

Por eso M2 toma la **0032** y M4 la **0033**, salvo que se fusione antes otra PR con migración
(ADR-EAP-003).

**Fábrica (F1–F5):** las fases de producto de
[SOFTWARE_FACTORY.md](SOFTWARE_FACTORY.md) (ADR-EAP-004) se intercalan en la ruta crítica. Cada una
es la primera consumidora real del hito anterior.

## Validación común a todas las fases

`ruff check .`, `ruff format --check .`, `mypy packages products apps`, `pytest` (incluido el test de
paridad PostgreSQL en CI con 3.12), `tests/frontend/run.sh`, `cargo test` y `clippy` si se toca Rust,
`bandit`, `pip-audit`. Cada fase termina con la lista de lo que **no** se ha podido verificar.

---

## M1 — Architecture and Contracts ✔

1. **Objetivo:** fijar arquitectura, decisiones y contratos sin tocar el runtime.
2. **Estado:** hecho en esta rama.
3. **Reutiliza:** ADR-0005, 0024, 0050, 0051, APEX OS (PR #120), MEMORY (PR #157).
4. **Modifica:** `docs/decisions/README.md` (índice).
5. **Nuevos:** `products/agent_runtime/contracts.py`, `tests/unit/test_agent_contracts.py`,
   `docs/enterprise/*`, ADR-EAP-001/002/003.
6. **Migraciones:** ninguna.
7. **Riesgos:** decisiones propuestas no aceptadas → los contratos son puros y se pueden ajustar sin
   coste.
8. **Pruebas:** 41 tests de contrato (estados, límites, herramientas, mensajes, autonomía, reintentos).
9. **Aceptación:** suite completa verde; ningún módulo existente importa todavía `contracts`.
10. **Evidencias:** resultados de Ruff, Mypy, pytest y E2E en la descripción de la PR.

## M2 — Agent Registry ✔

**Hecho (rama `feat/enterprise-m2-agent-registry`):**

- Migración aditiva `0032_agent_registry` (era la 0026 hasta fusionar; ver PR_TRIAGE.md §7), en SQLite y
  PostgreSQL. En PostgreSQL incluye RLS.
- `products/agent_runtime/registry.py`: reglas y versiones. No importa de otros productos.
- `apps/api/nexaro_api/agent_registry.py`: compone los agentes de `personal_ai` con las
  versiones. Va en la capa de aplicación porque los productos no se importan entre sí
  (`tests/unit/test_architecture.py`).
- Cambios en `org_agents.py`, su router y `schemas.py`.
- Dos rutas de versiones.
- 19 tests nuevos (integración y unidad), un caso más en `test_upgrade_paths` (actualizar desde
  la versión 25) y el inventario de rutas actualizado.

**Desviaciones respecto al plan:**

- **Sin cambios en `frontend/js/views/agents.js`.** Esa vista gestiona agentes personales; los de
  organización no tienen interfaz. Su vista llega con M8 (Command Center).
- **Los agentes personales no se versionan.** Siguen como hoy. Entrarán al registro cuando M4 los
  ejecute en la organización «Personal».
- **Versionado limitado al comportamiento.** Nombre, descripción, categoría y estado no crean
  versión.


1. **Objetivo:** versiones inmutables de agentes con rol, capacidades, perfil de modelo, herramientas,
   nivel de autonomía y límites.
2. **Estado:** perfiles en `agents`, `user_agents` y `AGENTS` integrados; sin versiones.
3. **Reutiliza:** `org_agents.py`, `custom_agents.validate_agent_data`, permisos `agents:manage/run`.
4. **Modifica:** `org_agents.py`, `routers/org_agents.py`, `schemas.py`, `frontend/js/views/agents.js`.
5. **Nuevos:** `products/agent_runtime/registry.py`, tests de registro y aislamiento.
6. **Migraciones:** aditiva — `agent_versions` (FK compuesta), columnas `current_version`, `role`,
   `updated_at` en `agents`. Dos dialectos + paridad.
7. **Riesgos:** romper agentes existentes → la migración crea la versión 1 de cada agente con sus
   datos actuales; las rutas actuales siguen respondiendo igual.
8. **Pruebas:** CRUD, versionado inmutable, ⊆ herramientas del base, aislamiento entre organizaciones,
   desactivar en vez de borrar con ejecuciones.
9. **Aceptación:** todos los tests previos de agentes sin cambios; E2E de agentes verde.
10. **Evidencias:** test de actualización desde una base con agentes reales (copia anonimizada).

## M4 — Task Engine ✔

**Hecho (rama `feat/enterprise-m4-task-engine`, apilada sobre M2):**

- **Migración `0033_agent_run_engine`** (era la 0027 hasta fusionar), en SQLite y PostgreSQL:
  - reconstruye `agent_runs` sin perder filas, mapeando los estados antiguos;
  - añade `agent_run_steps`;
  - añade `agent_messages`, solo anexado y con RLS en PostgreSQL.
- **`products/agent_runtime/engine.py`:**
  - estados validados por `contracts.transition`;
  - idempotencia, arrendamientos, recuperación y plazos;
  - cancelación en cascada, límites de pasos y de delegación;
  - resolución humana de ejecuciones bloqueadas.
- **`products/agent_runtime/runner.py`:** bucle con plazo por paso; `AGENT_RUNS_ENABLED=false` por
  defecto.
- **`routers/agent_runs.py`:** seis rutas.
- **Tests:** 24 nuevos (motor, API y actualización desde el esquema anterior). Los contratos de
  tablas reservadas y de rutas se han actualizado a propósito.

**Desviaciones respecto a ADR-EAP-002** (ver su anexo):

- El arrendamiento va en el paso, no en la ejecución.
- No hay columna `version`: basta `BEGIN IMMEDIATE` y la condición de estado en el `UPDATE`.
- Sin `project_id` hasta que la Fábrica (F1) lo necesite.
- **SQLite:** la reconstrucción copia y vuelve a crear `tasks`, porque con claves foráneas activas
  no se puede borrar `agent_runs` mientras `tasks` la referencia.

**Límite conocido:** aún no hay manejadores registrados, así que con el bucle activado cualquier
paso se bloquea con `no_handler`. Los registran M3 (orquestador) y M6 (herramientas).


1. **Objetivo:** ejecuciones persistentes con los siete estados, idempotencia, arrendamientos,
   plazos, recuperación e historial.
2. **Estado:** `agent_runs` y `tasks` reservadas, sin código que las use.
3. **Reutiliza:** `agent_runs`, `begin_write`, auditoría, `contracts.TaskStatus/transition/may_retry`.
4. **Modifica:** `apps/api/nexaro_api/main.py` (arranque del bucle tras bandera), `settings.py`,
   `tests/unit/test_reserved_tables.py` (a propósito, ADR-EAP-002).
5. **Nuevos:** `products/agent_runtime/engine.py`, `routers/agent_runs.py`.
6. **Migraciones:** reconstrucción no destructiva de `agent_runs` (copia y mapeo de estados) +
   `agent_run_steps` + `agent_messages` (solo anexado).
7. **Riesgos:** la reconstrucción en SQLite; reintentos con efectos; el bucle bloqueando el event loop
   (las llamadas a SQLite van a un hilo, como hoy).
8. **Pruebas:** máquina de estados con la base real, idempotencia, dos reclamadores simultáneos,
   reinicio a mitad de paso con y sin efecto, plazo vencido, cancelación en cascada, aislamiento.
9. **Aceptación:** un reinicio nunca repite un paso con efecto; bandera desactivada = comportamiento
   actual idéntico.
10. **Evidencias:** test de actualización con filas en todos los estados antiguos.

## M6 — Tool Registry ✔ (el adaptador MCP pasa a M6b)

**Hecho (rama `feat/enterprise-m6-tool-registry`):**

- **`products/agent_runtime/tools.py`:**
  - contratos `documents.search`, `python.run` y `python.unittest`;
  - validador sin dependencias de un subconjunto de JSON Schema: rechaza al registrar las palabras
    clave que no comprueba y es cerrado por defecto;
  - activación por organización y `step_spec`, que toma los flags del contrato.
- **`TOOL_CATEGORIES` del registro de agentes (M2):** ahora sale de los contratos.
- **`apps/api/nexaro_api/agent_tools.py`:** el único punto de autorización, que se aplica **al
  ejecutar cada paso**. Comprueba que la herramienta está registrada, que coincide la versión, que
  está activa, que el agente la tiene concedida y que quien lanzó la ejecución sigue teniendo el
  permiso. Después valida la entrada, aplica el tiempo máximo y valida la salida.
- **Manejadores y API:** manejador de `documents.search` conectado al bucle de M4, y API de
  inventario y activación.
- **Migración aditiva `0034_organization_tools`.**
- **Tests:** 25 nuevos.

**Desviaciones:**

- `personal_ai/agents.py` no lee del registro, porque los productos no se importan entre sí. Un
  test comprueba que `TOOL_PERMISSIONS` y los contratos coinciden.
- `python.*` tiene contrato pero no manejador. Necesita el proyecto y el workspace de la
  ejecución, que llegan con la Fábrica F1; hasta entonces sus pasos se bloquean con `no_handler`.
  Además, una herramienta sin equivalente de chat todavía no se puede conceder a un agente.
- `operations.py` no cambia: un control al importar asegura que cada operación tiene su contrato.

## M6b — Servidores MCP en contenedores ✔ (ADR-EAP-005, opción C)

**Hecho (rama `feat/enterprise-m6b-mcp-containers`, apilada sobre M6):**

- **`products/agent_runtime/mcp.py`:**
  - configuración que solo admite sockets bajo `/run/mcp/` (la aplicación no arranca si no es
    válida);
  - cliente JSON-RPC por socket Unix con límites;
  - descubrimiento, clasificación humana y reclasificación al cambiar el esquema.
- **`infrastructure/mcp/bridge.py`** (stdio ↔ socket Unix, solo biblioteca estándar) y un ejemplo
  de Compose.
- **`registry_tools` en las versiones de agente:** concesión explícita de herramientas que no son
  de chat. Sirve también para `python.*` en F1.
- **Manejador MCP genérico:** distingue «sin efecto seguro» de «efecto incierto».
- **Migración `0035_mcp_tools`** y API de administración.
- **Tests:** 16 nuevos, con el puente real y un servidor MCP falso.

## M6b — Decisión que se tomó

**Decisión necesaria:** dónde corren los procesos de los servidores MCP stdio.

- **A — En el contenedor del backend.** Es lo más sencillo, pero el proceso tendría los permisos
  del backend: base de datos, secretos y red.
- **B — En el ejecutor aislado (ADR-0051), sin red.** Es seguro, pero la mayoría de servidores MCP
  útiles necesitan red o ficheros.
- **C — Un contenedor por servidor**, con red y volúmenes declarados.

Lo ya decidido para cualquiera de las tres:

- cada herramienta MCP se registra como `ToolContract` desactivado;
- una persona la clasifica;
- pasa por el mismo `authorize`;
- los servidores remotos usan la defensa SSRF de `career/fetch.py`.

## M6 (plan original)

1. **Objetivo:** registro único de herramientas con contrato, riesgo, timeout, validación y auditoría.
2. **Estado:** una herramienta (`documents`) y dos operaciones (`python.run`, `python.unittest`).
3. **Reutiliza:** `TOOL_PERMISSIONS`, `permission_for_tool`, `operations.build_argv`, ejecutor.
4. **Modifica:** `personal_ai/agents.py` (lee del registro), `operations.py`.
5. **Nuevos:** `products/agent_runtime/tools/` (registro, validación, adaptador MCP stdio).
6. **Migraciones:** aditiva — herramientas activadas por organización.
7. **Riesgos:** segunda vía de permisos con MCP → el adaptador no tiene permisos propios.
8. **Pruebas:** entrada y salida inválidas, timeout, herramienta MCP desactivada por defecto, SSRF.
9. **Aceptación:** el chat actual con documentos funciona igual; ninguna herramienta sin contrato.
10. **Evidencias:** inventario generado del registro en la PR.

## M3 — Multi-Agent Orchestrator ✔

**Hecho (rama `feat/enterprise-m3-orchestrator`):**

- **`products/agent_runtime/orchestrator.py`** (puro): plan JSON validado con el subconjunto de
  esquema de M6 y reglas de grafo (ids, dependencias, ciclos, agentes); un plan no válido falla el
  paso y no se repara. Pasos `orchestrator.plan → dispatch (×n) → aggregate` y `agent.task` en las
  hijas.
- **Motor (M4):** un padre con subejecuciones activas pasa a `waiting` y no se le reclama ningún
  paso hasta que terminan. Cancelar el padre cancela las hijas (ya existía).
- **Hijas:** una por subtarea, `parent_run_id`, clave de idempotencia `padre:subtarea`, límites con
  un nivel de delegación menos y el resto iguales (`allows_delegation_of`). Contexto = solo los
  resultados de sus dependencias, delimitados como datos.
- **Composición** en `nexaro_api/agent_orchestration.py` (prompt de cada agente, proveedor de IA,
  atribución `experience=agent_run`).
- **API:** `orchestrate: true` al crear una ejecución. Solo un coordinador con
  `max_delegation_depth >= 1`; el resto, 422. Sin rutas nuevas ni migraciones.
- **Agregación determinista:** une los resultados en orden de plan. La revisión es M7.
- **Decisión sobre `council.py` (PR #160, abierta):** no se reutiliza. Combina varios modelos para
  una misma petición; aquí se agregan resultados de subtareas distintas. Si #160 se fusiona, podrá
  ser una estrategia de un agente trabajador, no del orquestador.
- **Tests:** 23 nuevos con un modelo falso determinista. Flujo de dos agentes de extremo a
  extremo, padre en espera, plan inválido (un intento, sin hijas), agente de otra organización,
  agente de organización como trabajador, fallo de subtarea y cancelación en cascada.

Traza de la prueba de aceptación (sin contenido):

```text
orchestrator.plan:completed
orchestrator.dispatch:completed   # crea «a» (research); el padre espera
orchestrator.dispatch:completed   # «a» terminó: crea «b» (writer) con el resultado de «a»
orchestrator.dispatch:completed   # todas terminadas
orchestrator.aggregate:completed
  research:completed
  writer:completed
```

**VERIFY:**

- Calidad de los planes con `qwen2.5:3b` real. Con un modelo pequeño se espera una tasa alta de
  `invalid_plan`; medir antes de F2.
- Coste: cada subtarea es una llamada completa al modelo local.

### Plan original

1. **Objetivo:** plan → subtareas → delegación → agregación con mensajes v1.
2. **Estado:** solo el planificador determinista (`reasoning/planner.py`).
3. **Reutiliza:** planner (plan base), gateway, motor M4, registro M2; `council.py` si PR #160 sigue.
4. **Modifica:** nada fuera de `agent_runtime` salvo la ruta de creación de ejecuciones.
5. **Nuevos:** `products/agent_runtime/orchestrator.py`.
6. **Migraciones:** ninguna (usa las de M4).
7. **Riesgos:** planes inválidos del modelo; coste en CPU → límites por defecto bajos, delegación 0.
8. **Pruebas:** modelo falso determinista; plan inválido; dependencias; cancelación en cascada.
9. **Aceptación:** flujo de dos agentes de extremo a extremo en tests sin Ollama.
10. **Evidencias:** traza de ejecución (sin contenido) en la PR.

## M5 — Advanced Autonomy Engine

1. **Objetivo:** políticas por organización, presupuestos, clasificación de datos, cuatro ojos y
   parada de emergencia.
2. **Estado:** techo de autonomía como función pura (M1); presupuesto de nube en el gateway.
3. **Reutiliza:** `approvals`, `ai_gateway/policy.py`, reservas de PR #175.
4. **Modifica:** `approvals.py` (aprobador por rol; aditivo), `routers/agent_approvals.py`.
5. **Nuevos:** `products/agent_runtime/policy.py`.
6. **Migraciones:** aditivas — `agent_policies`; `organization_id`, `run_step_id` en `agent_approvals`.
7. **Riesgos:** romper la semántica de ADR-0050 → sus tests no se tocan.
8. **Pruebas:** nivel efectivo = mínimo; quien lanza no aprueba riesgo alto; parada < 1 s.
9. **Aceptación:** ninguna ruta permite elevar permisos desde un agente.
10. **Evidencias:** matriz de pruebas de política en la PR.

## M7 — Supervisor Agent

Revisión determinista + del modelo; decisiones `accept | redo | escalate`; `escalate` crea una tarea
para una persona en `tasks`. Sin migraciones. Aceptación: el supervisor no tiene herramientas de
escritura (validado al registrar).

## M8 — Enterprise Command Center

Vistas ES Modules para ejecuciones, aprobaciones, políticas, presupuestos y métricas, partiendo de
PR #139. Modern Web Guidance y Baseline antes de implementar; axe en E2E. Sin framework.

## M9 — Security Hardening

`organization_id` en `audit_events`; tests de aislamiento en todas las tablas nuevas; batería
adversarial (prompt injection indirecta, escalada de permisos) — piloto Promptfoo solo contra Ollama
local si se acepta ADR-0046 (rama pendiente).

## M10 — Performance and Scalability

Benchmarks del motor con el modelo real. Pool de ejecutores, PostgreSQL en ejecución y rate limit
distribuido **solo** si las mediciones o la reapertura de ADR-EAP-001 lo justifican.

## M11 — Enterprise Release Candidate

Checklist de release existente ampliado, SBOM, runbooks (parada de emergencia, recuperación de
ejecuciones bloqueadas, restauración incluyendo workspaces).

---

## Registro de números

| Recurso | Reservado para | Notas |
|---|---|---|
| Migraciones 0026–0030 | Ocupadas en `main` (#175, #170, #163 ×2, #176) | PR_TRIAGE.md §5 |
| Migración 0031 | `api_key_integration` (PLD, #144) | Fusionada el 2026-12-13 |
| Migraciones 0032 y 0033 | Enterprise M2 y M4 | Si no se fusiona antes otra con migración |
| Siguientes migraciones | M6, F1, M5 en ese orden | Número definitivo al fusionar |
| ADR | Serie `ADR-EAP-NNN` | No consume la serie numérica general |
