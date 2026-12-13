# ADR-EAP-002: Modelo de ejecución de agentes y contratos v1

- **Estado:** Aceptada e implementada en M4 (2026-12-13), con los ajustes del anexo
- **Fecha:** 2026-12-13
- **Relacionado:** ADR-0005, ADR-0024 (agentes de organización), ADR-0050 (aprobaciones), ADR-0051 (ejecutor), ADR-RUST-PYTHON-001, ADR-APEX-OS-001 (PR #120, propuesta), `docs/architecture/reserved-tables.md`

## Contexto

Hay que persistir ejecuciones multiagente sin crear implementaciones paralelas. El propietario decidió
(2026-11-29) conservar `agent_runs` y `tasks` para «ejecución y auditoría de agentes» y «Tasks».
`reserved-tables.md` documenta sus límites:

- `agent_runs.status` solo admite `queued | running | succeeded | failed | canceled`; el motor necesita
  siete estados (`pending | running | waiting | completed | failed | blocked | cancelled`).
- `agent_runs.agent_id` es `NOT NULL` y apunta a `agents` (de organización): no puede registrar
  ejecuciones de los agentes integrados (`developer`, `security`…).
- `tasks` modela **tareas de equipo** (asignadas a personas, `due_at`), no pasos de un agente.

## Opciones

| | Opción | Problema |
|---|---|---|
| **A** | **Ampliar `agent_runs` (reconstrucción en SQLite que copia filas) y añadir `agent_run_steps` y `agent_messages`** | Una migración con reconstrucción de tabla; debe copiar filas y mapear estados |
| B | Tabla nueva `agent_tasks` y dejar `agent_runs` sin usar | Duplica una tabla reservada para esto; contradice la decisión del 2026-11-29 |
| C | Mantener los estados de `agent_runs` y guardar el estado fino en otra columna | Dos fuentes de verdad para el estado |
| D | Usar `tasks` como motor de pasos | Mezcla tareas de personas con pasos de máquina; sus estados tampoco encajan |

## Decisión propuesta

**A.**

### Ejecución (`agent_runs`, ampliada)

- Estados del contrato `TaskStatus` (`products/agent_runtime/contracts.py`). Mapeo de filas existentes:
  `queued→pending`, `succeeded→completed`, `canceled→cancelled`; el resto igual. La migración no borra
  datos: crea la tabla nueva, copia, renombra (patrón SQLite) y en PostgreSQL cambia el `CHECK`.
- `agent_id` pasa a admitir `NULL` con una columna `builtin_agent`; un `CHECK` exige exactamente uno.
- Columnas nuevas: `parent_run_id` (delegación), `project_id` (opcional), `goal_digest`,
  `idempotency_key` con `UNIQUE (organization_id, idempotency_key)`, `autonomy_level`, `limits_json`,
  `deadline_at`, `attempt`, `lease_owner`, `lease_expires_at`, `version`, `updated_at`.
- Siguen las claves foráneas compuestas `(id, organization_id)` y la RLS en PostgreSQL.

### Pasos (`agent_run_steps`, nueva)

Un paso es una unidad que se reintenta o se aprueba: planificar, llamar a una herramienta, delegar,
revisar. Guarda `seq`, `kind`, herramienta y versión, estado, `approval_id`, intentos, tiempos,
`error_kind` y el digest del resultado. **No guarda el contenido** de entradas ni salidas.

### Mensajes (`agent_messages`, nueva, solo anexado)

Filas `AgentMessage` v1 con un `payload` acotado (32 KiB). Triggers impiden `UPDATE` y `DELETE`, como en
`audit_events`. Es el único canal entre agentes: ninguno lee ni escribe el estado de otro.

### `tasks` no cambia

Sigue siendo la tabla de tareas de equipo. Una ejecución puede crear tareas para personas usando su
`agent_run_id`, que ya existe.

### Contratos

- Fuente de verdad: **Python** (`products/agent_runtime/contracts.py`, Pydantic, ya dependencia).
- `crates/nexaro-contracts` no se amplía hasta que un componente Rust consuma estos tipos
  (ADR-RUST-PYTHON-001: Rust solo donde una medición lo justifique). Si llega, se comparten fixtures
  JSON como ya se hace con el router.
- Versión en el propio mensaje (`contract: "nexaro.agent_message.v1"`). Un cambio incompatible crea v2;
  los lectores rechazan versiones desconocidas.

### Motor de ejecución

- Dentro del proceso del backend: un bucle asíncrono que reclama trabajo con arrendamiento
  (`UPDATE … WHERE lease_expires_at < now AND version = ?`). Sin Celery, Redis ni broker.
- Al arrancar: los pasos `running` con arrendamiento caducado vuelven a `pending` si no tenían efecto
  en curso; si lo tenían, pasan a `blocked` (decide una persona). Lo garantiza `may_retry`.

## Trade-offs

- Reconstruir `agent_runs` en SQLite es la operación más delicada de M4. Se mitiga con: copia previa
  (ya existe `backup_before_migrations`), migración en una transacción y test de actualización con
  filas en todos los estados antiguos.
- Un solo proceso ejecuta los agentes: coherente con ADR-EAP-001 (A).

## Consecuencias

- `tests/unit/test_reserved_tables.py` cambiará **a propósito** en M4 (el propio test lo pide).
- `agent_approvals` necesitará `organization_id` y `run_step_id` opcionales (aditivo, M5).

## Anexo: ajustes al implementar (M4, 2026-12-13)

| Propuesta | Implementado | Motivo |
|---|---|---|
| Arrendamiento (`lease_owner`, `lease_expires_at`) en `agent_runs` | En `agent_run_steps` | Lo que se reclama y se recupera es un paso, no la ejecución |
| Columna `version` para concurrencia optimista | Sin columna | `BEGIN IMMEDIATE` (un único escritor) y `WHERE status = 'pending'` en el `UPDATE` bastan. Lo prueba el test de reclamadores concurrentes |
| `project_id` | Aplazado | Ningún consumidor lo usa aún; llegará con la Fábrica F1 como columna nula |
| Reconstrucción de `agent_runs` copiando filas | Además se copia y vuelve a crear `tasks` | Dentro de la transacción de migración no se pueden desactivar las claves foráneas, y SQLite cuenta la violación de un `DROP` aunque luego el `RENAME` la resuelva |
| `attempt` en la ejecución | En el paso | Los reintentos son por paso |
| Se añade | `agent_version` en la ejecución | Saber con qué versión del registro (M2) trabajó |

