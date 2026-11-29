# Inventario de integración de NEXARO

- **Fecha:** 2026-11-29
- **Base:** rama `feat/nexaro-ecosystem-integration` (encima del PR #33).
- **Método:** lectura del código, las migraciones, los routers, las vistas y la configuración; grep
  de cada tabla y servicio para comprobar si se usa. Lo que solo aparece en un documento de
  arquitectura objetivo (p. ej. `system-overview.md`) **no cuenta como existente**.

Clasificación: **Reutilizable** (sirve tal cual), **Ampliar** (existe pero le falta algo para el
ecosistema), **Integrar** (existe pero no está conectado), **Falta**, **Sin uso** (esquema sin
código que lo use), **Duplicado**.

## Plataforma

| Componente | Existe | API | Frontend | Base de datos | Estado |
|---|---|---|---|---|---|
| Autenticación (sesiones, registro con aprobación, Argon2) | Sí: `nexaro_core/identity` | `/api/auth/*` | login, registro, perfil | `users`, `sessions`, `app_settings` | Reutilizable |
| Roles de plataforma (`user`/`admin`) | Sí | `/api/admin/*` | Administración | `users.role` | Reutilizable |
| Organizaciones, miembros y permisos por rol | Sí: `nexaro_core/organizations` | `/api/organizations/*` | Organizaciones | `organizations`, `memberships`, `roles`, `permissions`, `role_permissions` | Reutilizable |
| Claves de API con permisos | Sí: `nexaro_core/api_keys` | `/api/organizations/{org}/api-keys`, `/api/v1/*` | Desarrollador | `api_keys` | Reutilizable |
| Límites (peticiones, generaciones simultáneas, cuerpo) | Sí: `limits.py`, `security/concurrency.py` | transversal | — | — | Reutilizable |
| Auditoría | Sí: `nexaro_core/audit` | `/api/admin/audit`, `/api/admin/security` | Seguridad, Administración | `audit_events` | Reutilizable |
| Observabilidad (logs JSON con `request_id`, métricas en memoria, estado) | Sí | `/api/admin/status`, `/api/health*` | Panel, Administración | — | Reutilizable |
| Uso de modelos (tokens, latencia, coste, métricas de inferencia) | Sí: `ai_gateway/usage.py` | `/api/admin/usage`, uso por clave | Administración, Desarrollador | `model_usage` | **Ampliado** (atribución, ADR-0029) |
| Avisos | Sí: `notifications.py` (derivados, sin tabla) | `/api/notifications` | campana | — | Reutilizable |
| Configuración | Sí: `nexaro_core/config` (pydantic-settings, `.env.example`) | — | — | — | Reutilizable |
| Migraciones versionadas SQLite + PostgreSQL con copia previa | Sí: `nexaro_core/database` | — | — | `schema_migrations` | Reutilizable |
| Docker | Sí: `Dockerfile`, `compose.yaml` (servicios `backend` y `ollama`) | — | — | volumen | Reutilizable; no hace falta otro servicio |

## Motor de IA

| Componente | Existe | API | Frontend | Base de datos | Estado |
|---|---|---|---|---|---|
| AI Gateway (router): rutas por proveedor, respaldo, reintentos, timeout, cortacircuitos, límites de entrada/salida, política de nube con presupuesto | Sí: `packages/ai_gateway` | `/api/models`, `/api/admin/models` | selector de modelo, Modelos | `model_usage` | Reutilizable. **Es el único punto de llamada**: chat, Writing y Data Lab pasan por él |
| Proveedores | Ollama (local); Bedrock y SageMaker (nube, opcionales) | — | — | — | Reutilizable |
| Selección de modelo por petición (`model_override`, sin respaldo) | Sí | campo `model` | selector | `conversations.model` | Reutilizable |
| Clasificación de tarea | Parcial: `classify_query` decide el tope de salida (corto/código/general) | — | — | — | **Ampliar**: no elige modelo por tarea (ver ecosystem-integration.md, «Pendiente») |
| Política de privacidad por tarea (p. ej. «sensible → local») | No | — | — | — | Falta. Hoy la nube exige activarla y presupuesto para todo el sistema |
| Guardia de temas restringidos | Sí: `personal_ai/guard.py` | transversal | — | — | Reutilizable (chat, Writing, Data Lab) |
| Llamada única para experiencias | Sí: `nexaro_api/assist.py::complete_once` | — | — | — | **Ampliado**: proyecto y atribución |

## Contexto, agentes y herramientas

| Componente | Existe | API | Frontend | Base de datos | Estado |
|---|---|---|---|---|---|
| Prompt de sistema por capas (plataforma → agente → instrucciones del agente → proyecto) | Sí: `build_system_prompt` | — | panel «Contexto» | — | Reutilizable: es el ensamblador de contexto común; ahora también lo usan Writing y Data Lab |
| Historial con presupuesto | Sí: `_recent_history` con `CHAT_HISTORY_MAX_CHARS` | — | — | `messages` | Reutilizable (solo chat) |
| Contexto visible | Sí: evento `start.context` | `/api/chat/stream` | panel «Contexto» | — | Reutilizable (solo chat) |
| Agentes integrados (7) | Sí: `personal_ai/agents.py` | `/api/agents` | selector, Agentes | — | Reutilizable |
| Agentes personales | Sí | `/api/agents/custom` | Agentes | `user_agents` | Reutilizable |
| Agentes de organización | Sí | `/api/organizations/{org}/agents` | Agentes | `agents` | Reutilizable |
| Perfil de agente común (`AgentProfile`) | Sí | — | — | — | Reutilizable: los tres tipos de agente convergen aquí |
| Historial de ejecuciones de agentes | No | — | — | `agent_runs` (reservada) | **Reservada** para agentes de organización ([reserved-tables.md](reserved-tables.md)) |
| Registro de herramientas | Mínimo: `TOOL_PERMISSIONS = {"documents": "documents:read"}` | — | interruptor de documentos | — | **Ampliar**: una sola herramienta; sin esquema ni ejecución genérica |
| Auditoría de uso de herramientas | Sí: `agent.tool` | — | — | `audit_events` | Reutilizable |
| Memoria del asistente | No (solo historial por conversación) | — | — | — | Falta |

## Datos y conocimiento

| Componente | Existe | API | Frontend | Base de datos | Estado |
|---|---|---|---|---|---|
| Conocimiento (documentos por organización, fragmentos, búsqueda léxica con raíces, respuestas con fuentes) | Sí: `personal_ai/documents.py` | `/api/organizations/{org}/documents*` | Conocimiento, chat (opt-in), adjuntar | `documents`, `document_chunks` | Reutilizable. Interfaz de recuperación común: `docs.search` |
| Documentos de usuario o de proyecto (sin organización) | No | — | — | — | Falta: hoy el conocimiento siempre pertenece a una organización |
| Embeddings / RAG vectorial | No | — | — | `embeddings` (reservada, contrato verificado) | **Reservada** para Conocimiento/RAG ([reserved-tables.md](reserved-tables.md)) |
| PDF a texto | Sí: `personal_ai/pdf.py` | `/documents/pdf` | Conocimiento, adjuntar | — | Reutilizable |
| Obsidian Vault (solo lectura, lista de correos permitidos) | Sí: `nexaro_core/obsidian` | `/api/obsidian/*` | **No** | — | **Integrar**: backend sin interfaz ni conexión con Conocimiento |
| Almacenamiento de archivos común | Sí (ADR-0030): `nexaro_core/files`, contenido por SHA-256 en la base | `/api/files*`, `/documents/from-file/{id}` | Archivos, Data Lab, Writing, Proyectos | `files`, `file_blobs`, `documents.file_id` | **Nuevo**; el chat lo usa para adjuntos (`message_files`). Pendiente: Research, agentes, Workspace |
| Proyectos | Sí | `/api/projects*` | Proyectos | `projects`, `conversations.project_id`, `writing_documents.project_id` | **Ampliado**: ahora agrupan también documentos de Writing |
| Biblioteca de prompts | Sí | `/api/organizations/{org}/prompts*`, `/api/prompt-catalogue` | Biblioteca | `prompts`, `prompt_versions` | Reutilizable |
| Tareas | No | — | — | `tasks` (reservada; permisos `tasks:*` sembrados) | **Reservada** para Tasks ([reserved-tables.md](reserved-tables.md)) |
| Proveedores de modelo en BD | No (se configuran por entorno) | — | — | `model_providers` (reservada) | **Reservada** como catálogo por organización del AI Router ([reserved-tables.md](reserved-tables.md)) |
| Suscripciones | Solo alta al crear organización | — | — | `subscriptions` | Sin uso funcional (preparación de monetización) |

## Experiencias

| Experiencia | Backend | Frontend | Persistencia | Pasa por el gateway | Proyecto | Estado |
|---|---|---|---|---|---|---|
| Chat | Sí | Sí | conversaciones y mensajes | Sí (`chat`, `api` con clave) | Sí | Integrada |
| Writing | Sí | Sí | documentos y versiones | Sí (`writing`) | Sí: instrucciones, agente y modelo del proyecto | **Integrada** (ADR-0029) |
| Data Lab | Sí (análisis) | Sí | archivos comunes, si el usuario guarda (ADR-0030) | Sí (`datalab`) | Sí, opcional | **Integrada**: guarda y abre desde Archivos; procesa en el navegador |
| Archivos | Sí | Sí | `files`, `file_blobs` | — | Sí | **Nueva** (ADR-0030) |
| Conocimiento | Sí | Sí | sí | Sí (preguntas) | Por organización | Integrada; Writing ya escribe en ella |
| Finanzas (gastos) | Sí | Sí | `expenses` | No usa IA | No | Módulo de negocio independiente |
| Agentes, Biblioteca, Modelos, Desarrollador, Organizaciones, Panel, Seguridad, Administración | Sí | Sí | sí | — | — | Integrados en la navegación común |
| Research, Workspace/Code, Automations, Security Lab, Voice, Image Studio, Model Arena, Prompt Studio | No | No | — | — | — | Falta (tabla de bloqueos en ADR-0027) |

## Duplicados encontrados

Ninguno en el código: un solo gateway, una sola autenticación, un solo historial, un solo registro
de agentes (tres orígenes que convergen en `AgentProfile`) y una sola configuración. Las únicas
redundancias aparentes son las **tablas reservadas** de la migración 2 (`embeddings`, `agent_runs`,
`tasks`, `model_providers`): se conservan por decisión del propietario y están auditadas en
[reserved-tables.md](reserved-tables.md).

## Repositorios del ecosistema

Evaluados a partir de su README y estructura (clon de solo lectura, 2026-11-29). No se ha copiado
código de ninguno.

| Repositorio | Qué es | Estado | Relación propuesta con NEXARO Personal AI |
|---|---|---|---|
| `NEXARO-PROJECT-HUB` | Índice de la familia NEXARO; declara a `NEXARO-PERSONAL-AI-` como base canónica de IA personal | Documentación + esqueleto | Ninguna integración: es el índice |
| `NEXARO-ERP` (privado) | ERP para pymes (FastAPI + SQLAlchemy + PostgreSQL), fases 1-5, multiempresa y contabilidad | Desarrollo inicial | **Servicio externo futuro**: consultarlo vía su API como herramienta de agente, con su propio control de acceso. No fusionar esquemas |
| `nexaro-ai` | Captación de leads y CRM (FastAPI + PostgreSQL), proyecto de portfolio | Exploración anterior | **Independiente**. El Hub la marca como exploración previa; no aporta servicios que falten aquí |
| `owasp-web-auditor` | Escáner pasivo de postura web (TypeScript, CLI, salida reproducible) | v1 CLI | **Herramienta de agente futura** para Security Lab: ejecutar la CLI aislada y leer su JSON; requiere registro de herramientas y autorización del objetivo |
| `nexaro-agency`, `nexaro-landing` | Operación de agencia y web pública | UNKNOWN: no inspeccionados | Independientes (sitios/servicios), sin integración prevista |
| `tor-osint`, `fastapi-saas-ecommerce` y otros | No forman parte de la familia NEXARO según el Hub | — | Fuera de alcance |
