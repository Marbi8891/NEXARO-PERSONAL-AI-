# Tablas reservadas: auditoría y preparación

- **Fecha:** 2026-11-29
- **Decisión del propietario (2026-11-29):** conservar `embeddings`, `agent_runs`, `tasks` y
  `model_providers`; no eliminarlas; prepararlas para Conocimiento/RAG, ejecución y auditoría de
  agentes, Tasks y AI Router, sin implementar duplicados.
- **Contrato:** `tests/unit/test_reserved_tables.py` (SQLite) y
  `tests/integration/test_postgres_schema.py` (mismas tablas y columnas en PostgreSQL).

## Estado común

- Las cuatro se crean en la migración 2 (`0002_platform.sql`, SQLite y PostgreSQL) y **ninguna
  migración posterior las cambia**. La 11 amplió `agents` (que sí se usa) sin tocarlas.
- **Ningún código las lee ni las escribe** (búsqueda en `apps`, `packages` y `products`). En una base
  recién migrada están vacías; ninguna migración ni el arranque escriben en ellas. En una base en
  producción también deberían estarlo (UNKNOWN: no hay acceso a la base del propietario; comprobar
  con `SELECT COUNT(*)` antes de integrar).
- Las cuatro son **de organización** (`organization_id NOT NULL`) con claves foráneas compuestas
  `(id, organization_id)`: una fila no puede apuntar a otra de una organización distinta. En
  PostgreSQL tienen RLS por organización (bucle de `0002_platform.sql`).

## Por tabla

### `embeddings` → Conocimiento / RAG

| Aspecto | Estado |
|---|---|
| Estructura | `chunk_id`, `model`, `dimensions`, `vector` (BLOB / `bytea`), único por (fragmento, modelo) |
| Relaciones | → `document_chunks(id, organization_id)` con borrado en cascada: borrar un documento borra sus vectores |
| Encaje | Directo: Conocimiento ya fragmenta en `document_chunks`. Un vector por fragmento y modelo permite cambiar de modelo de embeddings sin borrar los anteriores |
| Integración prevista | Al crear un documento, calcular el vector de cada fragmento con un modelo de embeddings de Ollama **a través del gateway** (no un cliente aparte) y combinar en `docs.search` la puntuación léxica actual con la similitud del vector |
| Bloqueos | El gateway aún no expone embeddings (`ChatProvider` solo completa); hace falta un modelo de embeddings instalado; búsqueda vectorial en SQLite sería por fuerza bruta (aceptable con ≤ 100 documentos por organización) y en PostgreSQL pgvector es UNKNOWN |
| Cambios de esquema necesarios | Ninguno |

### `agent_runs` → ejecución y auditoría de agentes

> **En uso desde Enterprise M4 (ADR-EAP-002):** reconstruida con los siete estados del contrato,
> agentes integrados (`builtin_agent`), idempotencia, plazos y versión del agente. Lo que sigue
> describe el estado reservado anterior. `tasks` no cambia.


| Aspecto | Estado |
|---|---|
| Estructura | `agent_id`, `triggered_by`, `status` (`queued`, `running`, `succeeded`, `failed`, `canceled`), `error_kind`, tiempos |
| Relaciones | → `agents(id, organization_id)` (agentes **de organización**), cascada; ← `tasks.agent_run_id` |
| Encaje | Bueno para ejecuciones de agentes de organización (ADR-0024), que ya tienen permiso `agents:run` |
| Límite real | `agent_id` y `organization_id` son NOT NULL y apuntan a `agents`: **no puede registrar** ejecuciones de agentes integrados ni personales, ni conversaciones sin organización. Cambiarlo exige reconstruir la tabla en SQLite: decisión aparte (NEEDS_HUMAN) |
| No duplicar | Las llamadas al modelo ya están en `model_usage` (con experiencia, agente y proyecto, ADR-0029) y el uso de herramientas en `audit_events` (`agent.tool`). `agent_runs` debe registrar la **ejecución** (estado y ciclo de vida), no repetir esos datos |
| Integración prevista | Cuando exista ejecución de agentes con herramientas (registro de herramientas, ecosystem-integration.md §7): una fila por ejecución de un agente de organización |
| Cambios de esquema necesarios | Ninguno para agentes de organización |

### `tasks` → Tasks

| Aspecto | Estado |
|---|---|
| Estructura | `title`, `status` (`open`, `in_progress`, `done`, `canceled`), `due_at`, `assignee_user_id`, `created_by`, `agent_run_id` opcional |
| Relaciones | → `organizations` (cascada), → `agent_runs(id, organization_id)` opcional, → `users` |
| Permisos ya sembrados | `tasks:read` (todos los roles) y `tasks:write` (propietario, administrador y miembro) en `role_permissions` |
| Encaje | Tareas de equipo de una organización, opcionalmente creadas por una ejecución de agente |
| Límite real | Sin `project_id` ni tareas personales (organización obligatoria). Para tareas dentro de un proyecto bastaría añadir una columna nula (`ALTER TABLE ... ADD COLUMN`), sin reconstruir nada |
| Cambios de esquema necesarios | Ninguno para tareas de organización; `project_id` opcional cuando se decida |

### `model_providers` → AI Router

| Aspecto | Estado |
|---|---|
| Estructura | `provider` (`ollama`, `bedrock`, `sagemaker`), `model`, `enabled`, `config_json` (nunca secretos), único por organización |
| Relaciones | → `organizations`; ← `agents.model_provider_id` (columna existente, siempre nula hoy) |
| Encaje | Catálogo **por organización** de modelos permitidos: el gateway seguiría siendo el único router; la tabla solo restringe qué modelos puede elegir cada organización |
| No duplicar | Los proveedores y rutas se configuran por entorno (`AI_PROVIDER_ORDER`) y los modelos instalados se descubren en Ollama: la tabla no debe repetir esa configuración, solo filtrarla |
| Integración prevista | `GET /api/models` y la selección de modelo de los agentes de organización consultan la tabla; sin filas, todo lo instalado está permitido (compatibilidad) |
| Cambios de esquema necesarios | Ninguno |

## Qué no se ha hecho

- No se ha borrado ni reconstruido ninguna tabla, ni añadido código que las use sin un consumidor
  real (sería una capa sin uso). La preparación es el contrato verificado y este plan.
