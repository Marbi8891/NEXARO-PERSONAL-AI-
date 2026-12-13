# Diseño de la plataforma de agentes

- **Estado:** M1, propuesta. Contratos implementados en `products/agent_runtime/contracts.py`
  (tests: `tests/unit/test_agent_contracts.py`). El resto, diseño.
- **Fecha:** 2026-12-13

## 1. Agent Registry (M2)

### Qué existe

Tres fuentes de agentes con las mismas reglas de herramientas (solo se pueden quitar respecto al
agente base): integrados (`personal_ai/agents.py`), personales (`user_agents`) y de organización
(`agents`). Permisos `agents:manage` y `agents:run`.

### Qué se añade

| Campo pedido | Dónde | Nota |
|---|---|---|
| agent_id, organization_id, owner_id (`created_by`), name, description, status, created_at | Existe en `agents` | — |
| updated_at | Columna nueva | — |
| version | Tabla `agent_versions` (inmutable) + `agents.current_version` | Cada cambio crea una versión; una ejecución guarda la versión que usó |
| role | Columna (`coordinator`, `worker`, `supervisor`) | Un supervisor no recibe herramientas de escritura (validación) |
| capabilities | En la versión: lista de etiquetas declarativas | Sirve al orquestador para elegir delegado; **no concede nada** |
| model_profile | En la versión: modelo preferido + tareas del router | Pasa al gateway como `model_override`/`model_fallbacks`, nunca lo salta |
| tools, permissions | En la versión: herramientas ⊆ las del agente base y registradas en M6 | El permiso real lo sigue comprobando la API por usuario |
| autonomy_level | En la versión, acotado por la política de la organización | La política gana siempre (AUTONOMY_MODEL §3) |
| execution_limits | En la versión: `ExecutionLimits` | Validado por el contrato |

**Borrado:** un agente con ejecuciones no se borra; pasa a `disabled`. Las versiones se conservan
mientras haya ejecuciones que las referencien. El borrado definitivo es una operación de
administración con aprobación (retención, M9).

**Personales:** se pueden usar en ejecuciones dentro de la organización «Personal» del usuario
(ADR-0035) sin copiar datos: la ejecución guarda `builtin_agent` o el id del agente.

## 2. Task Engine (M4)

### Estados

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running
    pending --> blocked
    running --> waiting: espera aprobación o subtarea
    running --> completed
    running --> failed
    running --> blocked: efecto incierto, límite o política
    running --> pending: recuperación sin efecto en curso
    waiting --> running
    waiting --> blocked
    waiting --> failed: aprobación rechazada o caducada
    blocked --> pending: una persona desbloquea
    blocked --> failed
    pending --> cancelled
    running --> cancelled
    waiting --> cancelled
    blocked --> cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

La tabla de transiciones es `contracts.TRANSITIONS`; cualquier otra lanza `ContractError`.

### Requisitos y cómo se cumplen

| Requisito | Mecanismo |
|---|---|
| Identificadores únicos | UUID v4 en ejecuciones, pasos y mensajes |
| Idempotencia | `UNIQUE (organization_id, idempotency_key)`: repetir la petición devuelve la ejecución existente |
| Persistencia | Ejecuciones y pasos en SQLite (ADR-EAP-001) |
| Concurrencia | `BEGIN IMMEDIATE` + columna `version`; quien reclama un paso escribe `lease_owner` y `lease_expires_at` |
| Deadlines | `deadline_at` por ejecución; el bucle cancela al vencer |
| Reintentos limitados | `may_retry`: solo sin efectos, idempotentes o con certeza de no aplicación; cada reintento con efecto necesita aprobación nueva |
| Recuperación | Al arrancar, arrendamientos caducados: sin efecto en curso → `pending`; con efecto → `blocked` |
| Historial | `agent_run_steps` + `agent_messages` (solo anexado) + `audit_events` |
| Trazabilidad | `organization_id`, `triggered_by` y `correlation_id` en cada fila; el `request_id` del log de acceso se guarda en la ejecución |

### Bucle

Un único bucle asíncrono en el proceso del backend (arranca en el `lifespan`), activado por
configuración (`AGENT_RUNS_ENABLED=false` por defecto, como `AGENT_EXECUTION_ENABLED`). Reclama un paso
cada vez por organización para no saturar Ollama en CPU. No hay workers externos.

## 3. Multi-Agent Orchestrator (M3)

```mermaid
sequenceDiagram
    autonumber
    participant API
    participant E as Engine
    participant O as Orchestrator
    participant G as AI Gateway
    participant P as Policy
    participant W as Agente trabajador
    participant S as Supervisor

    API->>E: crear ejecución (objetivo, agente coordinador, límites)
    E->>O: paso «plan»
    O->>G: pedir plan al coordinador (salida JSON validada)
    G-->>O: plan propuesto
    O->>P: ¿pasos y delegaciones dentro de la política y del presupuesto?
    P-->>O: aceptados / rechazados (con motivo)
    loop por cada subtarea aceptada
        O->>E: crear ejecución hija (parent_run_id, límites ⊂ los del padre)
        E->>W: AgentMessage kind=task
        W-->>E: AgentMessage kind=result (con evidencias)
    end
    O->>S: AgentMessage kind=review (plan + resultados)
    S-->>O: aceptar · rehacer (si el presupuesto lo permite) · escalar
    O->>E: agregar resultados y cerrar (completed / blocked)
```

Reglas:

- El plan del modelo se valida contra un esquema JSON. Si no valida, el paso falla; no se «interpreta».
- Delegación: `ExecutionLimits.allows_delegation_of` exige profundidad y presupuesto estrictamente
  menores. Profundidad máxima por defecto 0 (sin delegación) hasta activar L4.
- Dependencias entre subtareas: lista explícita en el plan; el motor solo arranca una subtarea cuando
  sus dependencias están `completed`.
- Cancelación: cancelar una ejecución cancela sus hijas no terminales en la misma transacción.
- Sin estado compartido: cada agente recibe su contexto en el mensaje `task`; nada más.

**Precedente a revisar:** `ai_gateway/council.py` (PR #160) combina varios modelos. Si la PR sigue
viva, se decide en M3 si su agregación se reutiliza como estrategia de «resultado agregado».

## 4. Tool Registry y adaptador MCP (M6)

- Cada herramienta es un `ToolContract` (nombre, versión, categoría, riesgo, efectos, idempotencia,
  permiso, timeout, esquemas de entrada y salida). El contrato impide declarar «sin efectos» una
  herramienta que escribe, ejecuta, comunica, administra u opera fuera.
- **Migración de lo existente:** `TOOL_PERMISSIONS` (`documents` → `documents:read`) pasa a ser la
  primera entrada del registro, y `python.run` / `python.unittest` (`operations.py`) las primeras de
  categoría `execute`. `permission_for_tool` sigue siendo el punto único de autorización.
- Validación: entrada contra `input_schema` antes de llamar; salida contra `output_schema` después.
  Una salida que no valida es un fallo del paso, no un dato.
- **MCP:** un adaptador traduce las herramientas de un servidor MCP a `ToolContract`. El adaptador no
  tiene permisos propios: cada herramienta MCP se registra (desactivada por defecto), se clasifica por
  una persona y pasa por la misma política y aprobaciones. Servidores MCP solo locales (stdio) en la
  primera versión; los remotos necesitan la misma defensa SSRF que `career/fetch.py`.
- Herramientas candidatas en orden de valor/riesgo: `documents.search` (lectura), `memory.search`
  (lectura, cuando exista NEXARO MEMORY), `workspace.read`, `workspace.write`, `python.unittest`,
  `python.run`.

## 5. Supervisor Agent (M7)

- Es un agente del registro con `role = supervisor`. Solo herramientas de lectura.
- Recibe plan y resultados como mensajes y responde `review` con una decisión del conjunto cerrado
  `accept | redo | escalate`, más los motivos.
- `redo` solo se ejecuta si el presupuesto de la ejecución lo permite y, si el paso tenía efectos,
  con aprobación nueva. `escalate` deja la ejecución en `blocked` con una tarea para una persona
  (tabla `tasks`).
- Comprobaciones deterministas antes que el modelo: esquema, límites, evidencias declaradas (p. ej.
  salida de `python.unittest`), tamaño. El modelo solo opina sobre lo que no se puede comprobar.

## 6. Comunicación entre agentes

```mermaid
flowchart LR
    C["Coordinador"] -- "task" --> M[("agent_messages<br/>solo anexado")]
    M -- "task" --> A["Trabajador A"]
    M -- "task" --> B["Trabajador B"]
    A -- "result" --> M
    B -- "result" --> M
    M -- "review" --> S["Supervisor"]
    S -- "accept · redo · escalate" --> M
    M --> C
```

Contrato `AgentMessage` v1: inmutable, sin campos extra, `payload` ≤ 32 KiB serializable, emisor ≠
receptor, zona horaria obligatoria. El orquestador es el único que enruta.

## 7. Contexto y memoria

- No se crea un «Context Manager» nuevo: el contexto de un paso se construye con lo que ya arma
  `personal_ai/service.py` (instrucciones de proyecto, reglas del agente) más el mensaje `task`.
- Los resultados de herramientas y documentos entran **delimitados como datos no confiables**
  (SECURITY_MODEL §4).
- Memoria persistente: la de NEXARO MEMORY (PR #157) como herramienta de lectura, con su propio
  consentimiento. Los agentes no escriben recuerdos en v1.

## 8. Observabilidad

Se reutiliza `model_usage` (tokens, modelo, agente, proyecto), `InferenceMetrics` y
`nexaro_core/observability`. Se añade por ejecución: pasos, llamadas a herramientas, duración, coste
(0 en local), resultado; agregados por organización en el Command Center. Nunca prompts ni salidas
completas.
