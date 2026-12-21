# Decisiones de arquitectura (ADR)

Formato: id, estado, contexto, opciones, decisión, razón, trade-offs, consecuencias, fecha.
Una decisión aceptada no se cambia en silencio: se propone un *DECISION REVIEW* y se añade un ADR que la sustituye.

| ADR | Título | Estado |
|---|---|---|
| [0001](0001-modular-monolith.md) | Monolito modular | Aceptada |
| [0002](0002-python-layout-and-dependencies.md) | Estructura Python y dependencias | Aceptada |
| [0003](0003-auth-sessions.md) | Autenticación por sesiones con cookie | Aceptada |
| [0004](0004-ai-gateway.md) | AI Gateway con política, coste y proveedores | Aceptada |
| [0005](0005-migrations-multitenancy-postgres.md) | Migraciones, multitenencia y PostgreSQL | Aceptada |
| [0006](0006-aws-infrastructure.md) | Infraestructura AWS como Terraform (no aplicada) | Propuesta implementada |
| [0007](0007-frontend-es-modules.md) | Frontend con ES Modules nativos bajo CSP estricta | Aceptada |
| [0008](0008-design-system.md) | Sistema de diseño con tokens, tema claro/oscuro y módulos solo si existen | Aceptada |
| [0009](0009-api-keys-developer-module.md) | Claves de API por organización como primer módulo real (Developer) | Aceptada |
| [0010](0010-security-module-from-audit.md) | Módulo Security como vista derivada de la auditoría | Aceptada |
| [0011](0011-api-key-scopes-and-read-api.md) | Permisos por clave de API, lectura de conversaciones y límite por clave | Aceptada |
| [0012](0012-documents-lexical-search.md) | Documentos por organización con búsqueda léxica (sin embeddings por ahora) | Aceptada |
| [0013](0013-finance-expenses.md) | Módulo Finance, primer alcance: gastos de la organización | Aceptada |
| [0014](0014-streaming-and-ollama-tuning.md) | Streaming real y parámetros de Ollama configurables | Aceptada |
| [0015](0015-sqlite-wal.md) | SQLite en modo WAL | Aceptada |
| [0016](0016-gateway-circuit-breaker-and-model-status.md) | Cortacircuitos del gateway y estado de modelos | Aceptada |
| [0017](0017-documents-in-chat.md) | Documentos en el chat (opt-in) | Aceptada |
| [0018](0018-pdf-documents.md) | Documentos PDF con texto | Aceptada |
| [0019](0019-restricted-topics-guard.md) | Bloqueo de preguntas sobre el modelo de IA y la infraestructura interna | Propuesta |
| [0020](0020-tutor-mode.md) | Modo tutor de programación | Aceptada |
| [0021](0021-compose-ollama-profile-and-smoke.md) | Ollama opcional por perfil, modelo comprobado y prueba de humo | Aceptada |
| [0022](0022-specialized-agents.md) | Agentes especializados con herramientas por permiso | Propuesta |
| [0023](0023-model-selection.md) | Selección de modelo por conversación | Propuesta |
| [0024](0024-organization-agents.md) | Agentes personales y de organización | Aceptada |
| [0025](0025-prompt-library.md) | Biblioteca de prompts como módulo de la plataforma | Aceptada |
| [0026](0026-conversation-first-interface.md) | Interfaz centrada en la conversación | Aceptada |
| [0027](0027-projects-and-context.md) | Proyectos, contexto visible y launcher de experiencias | Aceptada |
| [0028](0028-writing-and-datalab.md) | Writing y Data Lab | Aceptada (Data Lab revisada por 0030) |
| [0029](0029-ecosystem-integration.md) | Integración del ecosistema sobre los servicios existentes | Aceptada |
| [0030](0030-common-file-storage.md) | Almacenamiento común de archivos | Aceptada |
| [0031](0031-experience-agents.md) | Agentes del proyecto en Writing y Data Lab | Aceptada |
| [0032](0032-local-work-integration.md) | Temperatura, NEXARO Router, APEX (fase 1) y Learning Hub | Aceptada |
| [0033](0033-model-management.md) | Instalar y desinstalar modelos desde Administración | Aceptada |
| [0034](0034-natural-writing-engine.md) | NEXARO Natural Writing Engine | Aceptada |
| [0035](0035-admin-personal-space.md) | Espacio «Personal» del administrador | Aceptada |
| [0036](0036-software-factory.md) | Fábrica de software, fase 1: encargos de clientes | Aceptada |
| [0037](0037-career-assistant.md) | Career Assistant: alcance y relación con JobRadar | Aceptada |
| [0038](0038-career-offers-from-url.md) | Empleo: ofertas desde su enlace (con defensa SSRF) | Aceptada |
| [0039](0039-ai-error-diagnostics.md) | Diagnóstico de los fallos de IA (causa por código, log por intento) | Aceptada |
| [0040](0040-security-hardening-2026-11.md) | Hardening de seguridad: CSRF en dos capas, configuración de Docker, cadena de suministro | Aceptada |
| [0047](0047-router-model-pinned-per-conversation.md) | El router fija el modelo durante toda la conversación (revisa ADR-0032) | Sustituida por 0049 |
| [0049](0049-router-topic-per-turn-with-switch-cost.md) | Router por temática en cada turno, con coste de cambio, inventario declarado/medido y respaldo por modelo | Propuesta |
| [0050](0050-agent-approvals-server-side.md) | Aprobaciones de operaciones de agentes en el servidor, de un solo uso y ligadas a la operación exacta | Propuesta |
| [0051](0051-agent-executor-service.md) | Ejecución de agentes en un servicio aislado: sin red, uid propio, Landlock por ejecución y aprobación por operación | Aceptada |
| [0054](0054-pld-service-integration.md) | Integración con Python Learning Dashboard por `/api/v1/chat`: agente Milo, `store=false`, SENTINEL y respuesta uniforme | Propuesta |
| [0055](0055-pld-integration-admin.md) | Integración con Python Learning Dashboard en Administración: claves marcadas, métricas agregadas e interruptor | Propuesta |
| [0056](0056-nexaro-iam.md) | NEXARO IAM: Argon2id, sesiones con nivel de autenticación, MFA (TOTP, passkeys, códigos), recuperación; Google aplazado | Aceptada |
| [0057](0057-response-feedback.md) | Valoración de respuestas (NEXARO Intelligence, fase 1): tabla propia, motivo cerrado, informe sin aprendizaje automático | Propuesta |
| [0058](0058-hybrid-document-search.md) | Búsqueda híbrida local en documentos: embeddings de Ollama en la tabla `embeddings`, numpy en memoria, fusión RRF y degradación a BM25 | Propuesta |
| [0059](0059-project-documents.md) | Documentos de proyecto: `documents.project_id` en la organización del proyecto; el chat del proyecto busca solo en ellos | Propuesta |
| [0060](0060-writing-style-profiles.md) | Perfiles de estilo explícitos y privados para Writing | Aceptada |

## Serie Enterprise Agent Platform (`ADR-EAP-NNN`)

No consume la numeración general (ver ADR-EAP-003). Arquitectura en [`docs/enterprise/`](../enterprise/ENTERPRISE_ARCHITECTURE.md).

| ADR | Título | Estado |
|---|---|---|
| [EAP-001](ADR-EAP-001-persistence.md) | Persistencia: SQLite en ejecución, código nuevo preparado para PostgreSQL | Aceptada |
| [EAP-002](ADR-EAP-002-agent-execution-model.md) | Modelo de ejecución: `agent_runs` ampliada, pasos y mensajes; contratos v1 en Python | Aceptada (implementada en M4) |
| [EAP-003](ADR-EAP-003-migration-and-adr-numbering.md) | Numeración de migraciones y ADR entre ramas | Aceptada |
| [EAP-004](ADR-EAP-004-software-factory-on-eap.md) | La Fábrica de software como producto sobre la plataforma | Aceptada en lo principal (con puntos NEEDS_HUMAN) |
| [EAP-005](ADR-EAP-005-mcp-servers-in-containers.md) | Servidores MCP en contenedores propios, por socket Unix | Aceptada |

## Serie NEXARO Training (`ADR-TRAIN-NNN`)

No consume la numeración general (ver ADR-EAP-003). Arquitectura y auditoría en [`docs/training/`](../training/ARCHITECTURE.md).

| ADR | Título | Estado |
|---|---|---|
| [TRAIN-001](ADR-TRAIN-001-training-engine.md) | Motor de datasets, entrenamiento y evaluación: `trainer` fuera de proceso, evaluación antes del pipeline, base Qwen2.5 (Apache 2.0), fuentes de referencia a RAG | Aceptada |
| [TRAIN-002](ADR-TRAIN-002-linucb-model-selection.md) | LinUCB aplazado: ADR-0057 sigue vigente; condiciones para reconsiderarlo y diseño previsto | No adoptada por ahora |
| [TRAIN-003](ADR-TRAIN-003-dataset-validation.md) | Validación de datasets: detectores deterministas (datos personales, secretos, prompt injection), cuarentena sin redacción, reparto train/val/test por hash y aprobación humana | Propuesta |
| [TRAIN-004](ADR-TRAIN-004-trainer-service.md) | Servicio `trainer`: contrato por ficheros (sin acceso a la base), ejecución a demanda, `trainer-fetch` con red y volumen de modelos aparte, LoRA en CPU con límite de tamaño | Propuesta |
| [TRAIN-005](ADR-TRAIN-005-model-registry.md) | Registro de modelos afinados: adaptador GGUF sobre el base de Ollama, ciclo de vida con un activo por dataset y rollback, puerta de pérdida en test + `quality_eval` sin regresión | Propuesta |
