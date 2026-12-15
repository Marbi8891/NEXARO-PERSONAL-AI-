# API

Base `/api`. Dos formas de autenticarse:

- **Sesión (navegador):** cookie HttpOnly `SameSite=Strict`. Las rutas que modifican estado exigen
  cabecera `Origin` incluida en `ALLOWED_ORIGINS`.
- **Clave de API (programática):** `Authorization: Bearer nxr_…` solo en `/api/v1/*`; no usa cookies ni
  `Origin`. Ver [ADR-0009](docs/decisions/0009-api-keys-developer-module.md).

En producción `/docs` está desactivado. En desarrollo, la referencia generada (OpenAPI) está en `/docs`.

## Plataforma y sesión

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/health` | público | 503 genérico si Ollama no responde |
| GET | `/health/live` | público | liveness del proceso |
| POST | `/auth/register` | público | 403 mientras el registro público esté cerrado (por defecto); la cuenta queda pendiente |
| POST | `/auth/login` | público | limitado por IP+correo; error idéntico para usuario inexistente y clave errónea |
| GET | `/auth/me` | sesión | |
| POST | `/auth/logout` | sesión | revoca la sesión en servidor |
| POST | `/auth/password` | sesión + `Origin` | `{current_password, new_password}` (mín. 12, distinta de la actual) → `{changed, other_sessions_revoked}`. 403 si la actual no es correcta; 5 fallos → 429. Mantiene esta sesión y cierra las demás. Auditoría `auth.password_change` |

### IAM (ADR-0056, [docs/iam/](docs/iam/README.md))

Las rutas IAM están en `/api/auth`, **no** en `/api/v1`: ese prefijo es el de las claves de API y está exento del control CSRF. «Sesión parcial» = la contraseña es correcta pero falta el segundo factor. Con ella, el resto de la API responde `403 {"detail": {"code": "mfa_required" | "enrollment_required"}}`. `reauth_required` (403) pide `POST /auth/reauth` antes de repetir.

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| POST | `/auth/login` | público | Respuesta con `mfa`: `ok`, `mfa_required` o `enrollment_required` |
| GET | `/auth/me` | sesión parcial | `{user, mfa, aal}` |
| POST | `/auth/reauth` | sesión parcial + `Origin` | `{password}`. Abre una ventana de 10 min para operaciones sensibles. Limitado |
| GET | `/auth/sessions` | sesión | Sesiones propias: navegador, sistema, IP, última actividad, `aal` y `current` |
| DELETE | `/auth/sessions/{id}` | sesión + `Origin` | Una sesión propia. Ajena o inexistente → 404 |
| POST | `/auth/sessions/revoke-all` | sesión + `Origin` | Cierra todas las demás → `{revoked}` |
| GET | `/auth/security/events` | sesión | Historial de la propia cuenta, sin `details` |
| POST | `/auth/password/forgot` | público + `Origin` | `{email}` → 202 con un mensaje siempre igual. Envío en segundo plano. Limitado por IP y por correo |
| POST | `/auth/password/reset` | público + `Origin` | `{token, new_password}`. Un solo uso, ≤15 min. Cierra todas las sesiones y **no** toca el MFA |
| GET | `/auth/mfa` | sesión parcial | `{state, aal, totp, passkeys, recovery_codes_remaining, required_reason}` |
| POST | `/auth/mfa/totp/setup` | sesión parcial (sin factor pendiente) + reauth | `{secret, otpauth_uri, qr}` (QR SVG en data URI). Se muestra una sola vez |
| POST | `/auth/mfa/totp/confirm` | sesión parcial | `{code}` → `{enabled, recovery_codes}` (10, una sola vez). Sube la sesión a `aal2` y rota la cookie |
| POST | `/auth/mfa/verify` | sesión parcial | `{code}` TOTP. Sube a `aal2` y rota la cookie. Limitado y con antirreplay |
| POST | `/auth/mfa/recovery` | sesión parcial | `{code}` de recuperación, de un solo uso → `{recovery_codes_remaining}` |
| POST | `/auth/mfa/disable` | sesión + `Origin` | `{password, code}`. 409 si es tu último factor y tu cuenta lo exige |
| POST | `/auth/mfa/recovery-codes` | sesión + reauth | Genera códigos nuevos e invalida los anteriores |
| GET | `/auth/passkeys` | sesión | `{passkeys[{id, name, created_at, last_used_at, backed_up, aaguid}]}` |
| POST | `/auth/passkeys/register/options` · `/register` | sesión parcial (sin factor pendiente) + reauth | WebAuthn con credencial residente y UV obligatoria. Si era el alta obligatoria, sube a `aal2` |
| POST | `/auth/passkeys/authenticate/options` · `/authenticate` | público o sesión parcial + `Origin` | Con sesión `aal1`: segundo factor. Sin sesión: acceso sin contraseña (`aal2`). Limitado por IP |
| DELETE | `/auth/passkeys/{id}` | sesión + reauth | 409 si es tu último factor y tu cuenta lo exige |

## Obsidian Vault (solo lectura)

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/obsidian/status` | admin o `OBSIDIAN_ALLOWED_EMAILS` | Estado del Vault y número de notas Markdown |
| GET | `/obsidian/notes?limit=200&offset=0` | admin o lista | Listado paginado; excluye carpetas ocultas y configuración |
| GET | `/obsidian/note/{path}` | admin o lista | Lee una nota Markdown dentro del Vault; traversal y symlinks fuera del Vault rechazados; > `OBSIDIAN_MAX_NOTE_BYTES` → 413 |
| GET | `/obsidian/search?q=...&limit=20` | admin o lista | Búsqueda literal sencilla (salta notas grandes; como mucho `OBSIDIAN_MAX_FILES`) |

El Vault es del propietario: cualquier otro usuario recibe 403 (auditado como `obsidian.access`). 60 peticiones/minuto por usuario (`OBSIDIAN_REQUESTS_PER_MINUTE`).

Configuración Docker: `OBSIDIAN_VAULT_HOST_PATH` define el Vault del host; el contenedor lo monta como `/knowledge/obsidian` en modo read-only. Ver [guía de integración](docs/integrations/obsidian.md).

## NEXARO Personal AI

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/agents` | sesión | agentes (ADR-0022): `id`, `name`, `description`, `tools` (herramientas que puede usar; hoy solo `documents`). No incluye los prompts. Añade los agentes personales **activos** del usuario con `custom: true`, `base_agent` y `model`; su `id` vale en el campo `agent` del chat (422 «Agente no disponible» si es de otro usuario, está desactivado o no existe) |
| GET/POST | `/agents/custom` | sesión (+ `Origin` al escribir) | agentes personales del usuario. Crear: `{name, description?, category?, base_agent?, instructions?, tools?, model?, status?}` → 201. `base_agent` es uno de los predefinidos: hereda sus reglas y, como máximo, sus herramientas (`tools` fuera de ellas → 422). Nombre único por usuario; máximo 50. |
| GET/PATCH/DELETE | `/agents/custom/{id}` | sesión (+ `Origin`) | ver, editar (campos parciales; `status` `active`/`disabled`) y borrar. 404 si no es del usuario. |
| POST | `/agents/custom/{id}/duplicate` | sesión + `Origin` | copia «(copia)» que nace desactivada. Auditoría `agent.create/update/duplicate/delete`, sin nombre ni instrucciones |
| GET/POST | `/organizations/{org}/agents` | sesión (+ `Origin` al escribir) | agentes de la organización (ADR-0024). Ver: `agents:read`; crear: `agents:manage` (propietario y administrador), mismo cuerpo que `/agents/custom`. Nombre único por organización; máximo 100. |
| GET/PATCH/DELETE | `/organizations/{org}/agents/{id}` | sesión (+ `Origin`) | ver (`agents:read`), editar y borrar (`agents:manage`). Usarlos en el chat pide `agents:run`. Auditoría `org_agent.create/update/duplicate/delete`, sin nombre ni instrucciones |
| POST | `/organizations/{org}/agents/{id}/duplicate` | sesión + `Origin` | copia desactivada (`agents:manage`) |
| — | registro (Enterprise M2, ADR-EAP-002) | — | Además del cuerpo de `/agents/custom`, crear y editar aceptan `registry_tools` (herramientas del registro que no son de chat, p. ej. `mcp.<servidor>.<herramienta>` clasificadas; máximo 20; un supervisor no recibe ninguna con efectos), `role` (`coordinator`/`worker`/`supervisor`, por defecto `worker`), `capabilities` (etiquetas, máx. 20), `autonomy_level` (1-3; el 4 está desactivado → 422) y `execution_limits` (campos de `ExecutionLimits`). Solo un `coordinator` delega (`max_delegation_depth` ≥ 1); un `supervisor` no admite herramientas con efectos. La respuesta añade `version`, `role`, `capabilities`, `autonomy_level` y `execution_limits`. Un cambio de comportamiento (rol, base, instrucciones, herramientas, modelo, capacidades, autonomía o límites) crea una versión; nombre, descripción, categoría y estado no. Borrar un agente con ejecuciones → 409 (se desactiva) |
| GET | `/organizations/{org}/agents/{id}/versions` | sesión, `agents:read` | versiones inmutables, la más reciente primero. Otra organización → 404 |
| GET | `/organizations/{org}/agents/{id}/versions/{n}` | sesión, `agents:read` | una versión; inexistente → 404 |
| POST | `/organizations/{org}/runs` | sesión + `Origin`, `agents:run` | crea una ejecución (Enterprise M4): `{agent_id \| builtin_agent, goal, idempotency_key?}`. Con un agente de organización activo guarda su versión vigente, sus límites y su autonomía; con uno integrado, límites por defecto y L2. Misma clave y misma petición → 201 con `created: false` y la misma ejecución; misma clave y otra petición → 409. Agente inexistente, desactivado o de otra organización → 422. Auditoría `agent_run.create` sin el objetivo |
| GET | `/organizations/{org}/runs` | sesión, `agents:read` | ejecuciones, las más recientes primero; filtros `status` y `limit` (1-200) |
| GET | `/organizations/{org}/runs/{id}` | sesión, `agents:read` | ejecución con sus pasos (estado, intentos, digest del resultado; sin contenido). Otra organización → 404 |
| GET | `/organizations/{org}/runs/{id}/messages` | sesión, `agents:read` | mensajes `AgentMessage v1` (solo anexado): objetivo, entradas, resultados y cancelaciones |
| POST | `/organizations/{org}/runs/{id}/cancel` | sesión + `Origin`; quien la lanzó (con `agents:run`) o `agents:manage` | cancela la ejecución, sus subejecuciones y sus pasos abiertos; ya terminada → 409 |
| GET | `/admin/mcp/servers` | sesión, administrador de plataforma | servidores MCP configurados en `MCP_SERVERS` (ADR-EAP-005) y si responden |
| POST | `/admin/mcp/servers/{name}/discover` | sesión + `Origin`, administrador | `tools/list` del servidor → herramientas `unclassified`; si cambió su esquema, vuelven a `unclassified` y pierden el contrato. Devuelve `{new, changed, unsupported}`; no configurado → 404; no responde → 502 |
| GET | `/admin/mcp/tools` | sesión, administrador | herramientas MCP con su estado (`unclassified`, `classified`, `unsupported` con motivo) y su contrato |
| PUT | `/admin/mcp/tools/{name}` | sesión + `Origin`, administrador | clasifica: `{category, risk (1-4), side_effects, idempotent, required_permission, timeout_seconds}` → `ToolContract`. Las reglas del contrato se aplican (422). No activa nada: cada organización la activa (desactivada por defecto) y cada agente la recibe en `registry_tools` |
| POST | `/organizations/{org}/factory/repositories` | sesión + `Origin`, `agents:run` | registra un repositorio **público** `https://github.com/<dueño>/<repo>` (Fábrica F1, ADR-EAP-004); otro host → 422. Idempotente por dueño/repo |
| GET | `/organizations/{org}/factory/repositories` | sesión, `agents:read` | repositorios de la organización |
| POST | `/organizations/{org}/factory/repositories/{id}/audits` | sesión + `Origin`, `agents:run` | `{ref}` (por defecto `HEAD`): crea la auditoría y su ejecución en el motor (pasos `factory.fetch` → `factory.analyze` ×3 → `factory.finish`). Necesita `AGENT_RUNS_ENABLED=true` y el servicio ejecutor para avanzar |
| GET | `/organizations/{org}/factory/repositories/{id}/audits` | sesión, `agents:read` | últimas 50 auditorías |
| GET | `/organizations/{org}/factory/audits/{id}` | sesión, `agents:read` | estado, commit fijado, ficheros analizados y omitidos, recuento por severidad. Si la ejecución falló o se canceló, `failed` con su motivo. Otra organización → 404 |
| GET | `/organizations/{org}/factory/audits/{id}/findings` | sesión, `agents:read` | hallazgos (herramienta, regla, severidad, ruta, línea, mensaje, huella), de más a menos grave; filtros `severity`, `limit` (1-500), `offset`. Nunca incluyen el valor de un secreto |
| GET | `/organizations/{org}/factory/audits/{id}/report.md` | sesión, `agents:read` | informe Markdown determinista |
| GET | `/organizations/{org}/tools` | sesión, `agents:read` | registro de herramientas (Enterprise M6): contrato de cada una (categoría, riesgo, efectos, idempotencia, permiso, tiempo máximo, esquemas) y si está activa en la organización. Sin efectos → activa por defecto; con efectos → desactivada |
| PUT | `/organizations/{org}/tools/{name}` | sesión + `Origin`, `agents:manage` | `{enabled}`; herramienta no registrada → 404. Auditoría `agent_tool.enable`/`agent_tool.disable`. La autorización se repite al ejecutar cada paso: desactivar corta también los pasos pendientes |
| POST | `/organizations/{org}/runs/{id}/resolve` | sesión + `Origin`, `agents:manage` | decisión humana sobre una ejecución `blocked`: `{action: "retry"}` concede un intento más a los pasos bloqueados; `"fail"` la da por fallida. No bloqueada → 409 |
| GET | `/models` | sesión | modelos que se pueden elegir, descubiertos en el proveedor principal (Ollama `/api/tags`; nada fijo en código): `{provider, cloud, default_model, selectable, available, default_installed, fallback, models[{name, size_bytes, parameter_size, quantization}]}` (`cloud`: si el proveedor principal es de nube; `null` sin gateway). `available: false` si el proveedor no responde (lista vacía, no inventada); `selectable: false` si el proveedor no sabe listar modelos |
| POST | `/chat` | sesión | Campo opcional `model`: nombre de un modelo instalado o `auto`. Con nombre, ese modelo se usa en el proveedor principal **sin respaldo**: si no está instalado responde 422 con un mensaje claro (en streaming, evento `error`) y no se guarda el turno. `auto` vuelve al modelo configurado con sus rutas de respaldo. Sin `model` se usa el de la conversación. La elección se guarda en la conversación (`conversation.model`, `null` = automático) solo cuando el turno produce respuesta. |
| POST | `/chat` | sesión | `{message, conversation_id?, document_organization_id?, agent?, mode?}` → `{conversation_id, answer, agent, sources?}`. `agent`: `general` (por defecto), `developer`, `security`, `research`, `productivity`, `data`, `tutor`, `writer` o `milo` (tutor de Python Learning Dashboard, ADR-0054); 422 si no existe. `mode` (`general`/`tutor`, ADR-0020) se mantiene por compatibilidad y solo cuenta si no hay `agent`. Lo mismo en `/chat/stream` y `/api/v1/chat`. Con `document_organization_id` se consultan los documentos de esa organización: el agente debe tener la herramienta `documents` (403 «Este agente no puede consultar documentos» si no, p. ej. el tutor) y el usuario el permiso `documents:read` (404 si no es miembro, 403 sin permiso). `sources` lista los fragmentos usados. Cada uso o denegación de la herramienta queda en la auditoría como `agent.tool` (agente, herramienta, organización; nunca el contenido) |
| POST | `/chat/stream` | sesión | mismo cuerpo; respuesta `text/event-stream` con eventos JSON `start` (`conversation_id`, `agent` y `context`: `project` {id, name, instructions} o `null`, `documents_organization_id`, `agent`, `model`; ADR-0027), `sources` (solo con documentos; `sources`), `token` (`content`), `done` (`truncated`, `metrics`, `message_id`: id de la respuesta guardada, para valorarla; ADR-0057) o `error` (`code`, `message`; códigos en «Errores de IA»). 404 antes de emitir si la conversación es ajena. Cerrar la conexión cancela la generación y se guarda lo generado |
| GET | `/conversations` | sesión | solo las del usuario |
| GET/POST | `/projects` | sesión | proyectos propios (ADR-0027): lista con `conversation_count`, `last_activity` y `has_instructions`; crear con `{name, description?, instructions?, document_organization_id?, agent?, model?}` (201; 422 nombre repetido o datos no válidos; 404 si la organización no es tuya o 403 sin `documents:read`) |
| GET/PATCH/DELETE | `/projects/{id}` | sesión | detalle con `conversations` y `documents` (documentos del proyecto, ADR-0059; `null` si ya no puedes leer su organización); PATCH parcial; DELETE (204) conserva las conversaciones sin proyecto. Un proyecto ajeno es 404 |
| PUT | `/conversations/{id}/project` | sesión | `{project_id}` mete la conversación en un proyecto propio; `null` la saca. 404 si cualquiera de los dos no es tuyo |
| — | `/chat`, `/chat/stream` | sesión | `file_ids` opcional (máx. 5, ADR-0030): ids de archivos **propios** de `/api/files`. 404 «Archivo adjunto no encontrado» si alguno es ajeno o no existe (no se guarda nada); 422 si son más de 5. El texto entra en el contexto de ese mensaje como datos delimitados; lo que no se puede leer o no cabe se indica. `/chat` añade `attachments` a la respuesta; `/chat/stream` emite el evento `attachments` (`file_id`, `name`, `included`, `chars`, `truncated`, `note`) tras `start`, cuyo `context.attachments` es el número. `/api/v1/chat` no admite adjuntos (422). Ver [docs/architecture/chat-file-integration.md](docs/architecture/chat-file-integration.md) |
| — | `/chat`, `/chat/stream` | sesión | `project_id` opcional: solo al crear la conversación. Las instrucciones del proyecto se añaden al prompt, delimitadas y subordinadas; sus documentos no se consultan sin `document_organization_id` |
| GET | `/conversations/{id}` | sesión | 404 si no es del usuario. Cada mensaje lleva `agent`: el agente que dio la respuesta (`null` en los del usuario y en respuestas anteriores a la migración 7) y `attachments` (ADR-0030): `file_id`, `name`, `mime_type`, `kind`, `size_bytes`, `included`, `chars`, `note`; `file_id` y `name` son `null` si el archivo se borró; lista vacía sin adjuntos. Desde la migración 26 (ADR-0057) también `model` (modelo que respondió; `null` antes de la migración y en mensajes del usuario) y `feedback` (`{rating: up\|down, reason}` del propio usuario o `null`) |
| PATCH | `/conversations/{id}` | sesión + `Origin` | `{title}` (1–120 caracteres tras normalizar espacios; 422 si queda vacío o es más largo). Devuelve `{id, title}`. 404 si no es del usuario. Queda `conversation.rename` en la auditoría, sin el título. Sin título propio, la lista usa el primer mensaje |
| DELETE | `/conversations/{id}` | sesión + `Origin` | 204. Borra la conversación y todos sus mensajes (incluidas las creadas con claves de API); 404 si no es del usuario. Queda `conversation.delete` en la auditoría |
| PUT | `/messages/{id}/feedback` | sesión + `Origin` | Valora una respuesta del asistente de una conversación propia (ADR-0057): `{rating: "up"\|"down", reason?}`; `reason` solo con `down` y de la lista `incorrect`, `incomplete`, `ignored_instructions`, `unsafe`, `too_slow`, `other` (sin texto libre; campos extra → 422). Sustituye la anterior. 404 idéntico si el mensaje es ajeno, del usuario o no existe. Auditoría `message.feedback` sin la valoración |
| DELETE | `/messages/{id}/feedback` | sesión + `Origin` | Quita la valoración (204, idempotente); 404 si el mensaje no es una respuesta propia. Auditoría `message.feedback_clear` |
| GET | `/admin/intelligence/feedback?days=30` | admin | Calidad percibida por modelo y agente en los últimos `days` (1–365; 422 fuera): `{days, min_sample, groups[{model, agent, up, down, total, approval_rate, enough_data, reasons}]}`. Sin contenido ni usuarios. `enough_data` es `false` con menos de `min_sample` valoraciones |

## Writing y Data Lab (ADR-0028, ADR-0029)

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET/POST | `/writing` | sesión (+ `Origin` al escribir) | documentos propios; `?project_id=` filtra. Crear: `{title, kind?, content?, project_id?}` → 201. `kind`: `document`, `email`, `report`, `article`, `cv`, `cover_letter`, `proposal`. La lista no trae el texto (`characters`) |
| GET/PATCH/DELETE | `/writing/{id}` | sesión (+ `Origin`) | PATCH parcial; cambiar título o texto crea una versión (máx. 50). Ajeno: 404. Auditoría `writing.create/delete`, sin contenido |
| GET | `/writing/{id}/versions` | sesión | `version`, `title`, `characters`, `created_at`, de la más reciente a la más antigua |
| POST | `/writing/{id}/versions/{n}/restore` | sesión + `Origin` | crea una versión nueva con el contenido de `n` |
| POST | `/writing/{id}/assist` | sesión + `Origin` | `{action, text, tone?, instruction?, model?}` → `{proposal, refused, action}`. No guarda nada. Si el documento está en un proyecto, usa sus instrucciones, su agente (integrado, personal o de organización, con las mismas reglas que el chat; si no se puede usar, `productivity`) y su modelo (salvo `model`). ADR-0031 |
| POST | `/writing/naturalize` | sesión + `Origin` | NEXARO Natural Writing Engine (ADR-0034). `{text (≤6000), kind?, mode? (natural_rewrite, editorial, professional, academic, technical, personal_voice, minimal), tone? (auto o los de assist), edit_level? (light, balanced, deep), language? (auto, es, en), analysis?, sample_file_ids? (≤3, archivos propios, solo personal_voice), project_id?, model? («router» admitido), temperature?}` → `{refused, original_text, rewritten_text, analysis {original, rewritten, resolved} \| null, fidelity {ok, missing, added}, changes {segments, changes, similarity, unchanged}, truncated, model_used, routing, prompt_version, processing_time_ms}`. No guarda nada. Las puntuaciones son heurísticas de calidad editorial, no un detector de IA. Archivo o proyecto ajeno: 404 |
| POST | `/datalab/analyze` | sesión + `Origin` | `{question, summary, project_id?, model?}` → `{answer, refused}`. `summary`: esquema, estadísticas y hasta 50 filas de muestra calculados en el navegador. `project_id` de otro usuario: 404 |

## Fábrica: encargos de clientes (ADR-0036)

Solo del propietario: lo ajeno responde 404. Importes en céntimos, IVA en puntos básicos (2100 = 21 %).

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET/POST | `/factory/engagements` | sesión (+ `Origin` al crear) | Lista con `hours` total y `organization_id`. Crear: `{client_name, title, brief?, project_id?, organization_id?, create_project?, hourly_rate_cents?, contingency_pct?, vat_bp?}` → 201; sin importes usa `FACTORY_*`. Sin `organization_id` se usa la única organización activa del usuario (con varias o ninguna, `null`); una organización a la que no pertenece → 404. Auditoría `factory.create` |
| GET/PATCH/DELETE | `/factory/engagements/{id}` | sesión (+ `Origin`) | GET trae `requirements`, `work_items` (`hours` decimal) y `budget {hours, subtotal_cents, contingency_cents, base_cents, vat_cents, total_cents, phases}`. PATCH parcial, incluido `organization_id` (`null` la desliga; ajena → 404) y `status` (`brief`, `requisitos`, `presupuesto`, `propuesta`, `en_curso`, `entregado`, `cancelado`). DELETE 204; no borra el proyecto ni la propuesta. Auditoría `factory.delete` |
| PUT | `/factory/engagements/{id}/requirements` | sesión + `Origin` | `{items: [{kind (funcional, no_funcional, supuesto, pregunta), text, origin? (ia, usuario)}]}` (≤100). Sustituye la lista |
| PUT | `/factory/engagements/{id}/work-items` | sesión + `Origin` | `{items: [{phase, description, hours (0,01–1000), origin?}]}` (≤200). Sustituye la lista |
| POST | `/factory/engagements/{id}/requirements/suggest` | sesión + `Origin` | `{model? («router» admitido), temperature?}` → `{items, ignored_lines, refused, model_used, truncated}`. Exige brief. No guarda nada |
| POST | `/factory/engagements/{id}/work-items/suggest` | sesión + `Origin` | igual; `items` con `phase`, `description`, `hours` (0,25–200) |
| POST | `/factory/engagements/{id}/proposal` | sesión + `Origin` | Crea o actualiza (versión nueva) un documento de Writing `proposal` con lo guardado, en el proyecto del encargo → `{document_id, created, version}`. Auditoría `factory.proposal`, sin contenido |
| GET/POST | `/factory/engagements/{id}/quote-drafts` | sesión (+ `Origin` al crear) | Borradores de presupuesto (modo QUOTE). Crear: `{requirements: [...], work_items: [{phase, description, hours, origin?, covers?}]}` → 201, sin tocar el encargo; `covers` son posiciones de requisitos. Devuelve `checks` deterministas (`warning`/`info`), `warnings`, `stale` y `budget` calculado con la tarifa, imprevistos e IVA del encargo. Referencias inexistentes o desglose vacío → 422. Auditoría `factory.quote_draft.create` |
| GET | `/factory/engagements/{id}/quote-drafts/{draft}` | sesión | Borrador completo. Ajeno o de otro encargo → 404 |
| POST | `/factory/engagements/{id}/quote-drafts/{draft}/apply` · `/discard` | sesión + `Origin` | Solo una persona: `apply` copia requisitos y desglose al encargo (200 con el encargo); `discard` → 204. Ya decidido, o encargo cambiado desde el borrador (`stale`) → 409. Auditoría `factory.quote_draft.apply` / `.discard` |

## Empleo: Career Assistant (ADR-0037)

Todo es del usuario de la sesión: lo ajeno responde 404. La IA solo propone; la puntuación la calcula el servidor. Con proveedores en la nube habilitados, las rutas que llaman al modelo exigen `allow_cloud: true` (si no, 409).

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET/PUT | `/career/profile` | sesión (+ `Origin` al guardar) | `{profile, items}`. PUT parcial: datos, preferencias (`accepts_*`, `min_salary_cents`, `has_vehicle`...) |
| POST | `/career/profile/items` | sesión + `Origin` | `{kind (experience, education, certification, skill, language, project), title, organization?, start_month? (AAAA-MM), end_month?, status?, level?, category?, description?, details?, related_item_id?, needs_verification?}` → 201 |
| PATCH/DELETE | `/career/profile/items/{id}` | sesión + `Origin` | El tipo no cambia. `needs_verification: true` = se guarda pero nunca es evidencia |
| POST | `/career/profile/import` | sesión + `Origin` | `{format: nexaro-career-profile \| nexaro-career-export, profile?, items}` (≤500). Idempotente (tipo+título+organización), todo o nada. Enlaces por `key`/`related` o `id`/`related_item_id`. Auditoría `career.import` |
| POST | `/career/profile/document` | sesión + `Origin` | Crea o actualiza en Writing el contexto profesional generado con el perfil (sin IA) → `{document_id, created, version}`. Auditoría `career.context_document` |
| GET | `/career/export` | sesión | Perfil, ofertas, candidaturas, análisis e historial. Auditoría `career.export` |
| DELETE | `/career/profile` | sesión + `Origin` | Borra todo lo de Empleo (los documentos de Writing se conservan). Auditoría `career.delete_all` |
| GET/POST | `/career/applications` | sesión (+ `Origin` al crear) | Lista con la última puntuación. Crear: `{raw_text, url?, source? (paste, manual), campos de la oferta?}` → 201; duplicada → 409 con `detail.application_id` |
| POST | `/career/applications/from-url` | sesión + `Origin` | `{url}` → 201 `{application, fetch: {method (jobposting, page_text), truncated, url}}`. Lee la página una vez con defensa SSRF (ADR-0038). 409 si ya existe (`detail.application_id`), 422 si no se puede leer, 403 si `CAREER_URL_FETCH_ENABLED=false`. Auditoría `career.create_url` |
| GET/PATCH/DELETE | `/career/applications/{id}` | sesión (+ `Origin`) | GET: oferta, requisitos, último análisis (con fortalezas, carencias, riesgos) e historial. PATCH: `status` (12 estados), fechas, notas, `offer {...}` |
| PUT | `/career/applications/{id}/requirements` | sesión + `Origin` | `{items: [{importance (obligatorio, valorable), category, text, origin?}], extracted_model?}` (≤60) |
| POST | `/career/applications/{id}/extract` | sesión + `Origin` | Propuesta de campos y requisitos → `{fields, requirements, ignored_lines, input_truncated, truncated, refused, model_used}`. No guarda |
| POST | `/career/applications/{id}/match/suggest` | sesión + `Origin` | `{positions (1-8)}` → veredictos propuestos con evidencias de los elementos enviados. Solo elementos verificados. No guarda |
| POST | `/career/applications/{id}/match` | sesión + `Origin` | `{verdicts: [{position, verdict, evidence, note?}], model?, requirements_revision}` (`offer.requirements_revision` de los requisitos revisados; 422 si han cambiado). «cumple/parcial» exigen evidencias verificadas del propio perfil. Puntuación calculada por el servidor. Auditoría `career.match` |

## Archivos: almacenamiento común (ADR-0030)

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/files?project_id=&kind=` | sesión | archivos propios (`kind`: `data` o `document`) y `usage`: `files`, `used_bytes`, `quota_bytes`, `max_file_bytes`, `max_files` |
| POST | `/files?name=&project_id=&source=` | sesión + `Origin` | cuerpo crudo con su `Content-Type` (o el de la extensión si es genérico). CSV, TSV, JSON, TXT, Markdown o PDF; se comprueba el contenido. Única ruta que admite hasta `FILE_MAX_BYTES` (10 MiB). 201; 413 tamaño o cuota; 415 tipo; 422 contenido no válido; 404 proyecto ajeno. `source`: experiencia de origen (`files`, `datalab`, `writing`...). Auditoría `file.upload` sin nombre |
| GET | `/files/{id}` | sesión | metadatos. Ajeno: 404 |
| GET | `/files/{id}/content` | sesión | descarga siempre como adjunto, con `nosniff` y CSP `sandbox` |
| PATCH | `/files/{id}` | sesión + `Origin` | `{name?, project_id?}` (`null` lo saca del proyecto) |
| DELETE | `/files/{id}` | sesión + `Origin` | 204; el contenido se borra si ningún otro archivo lo usa. Auditoría `file.delete` |

## Panel y avisos

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/dashboard?days=14` | sesión | `days` 1–90. `activity`: conversaciones, mensajes, última actividad, mensajes por día (sin huecos: los días sin datos valen 0) y 5 conversaciones recientes. `admin` (solo administradores de plataforma, `null` si no): cuentas (total, pendientes, inactivas), peticiones al modelo por día, coste del mes y contadores de seguridad de 24 h |
| GET | `/notifications` | sesión | Avisos derivados del estado real en cada consulta (no se guardan). Todos: modelo de IA no disponible. Administradores: solicitudes pendientes, ≥5 accesos fallidos en 1 h, registro público abierto. Sin correos ni IPs |

## Organizaciones

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/organizations` | sesión | organizaciones del usuario y su rol |
| POST | `/organizations` | admin plataforma | el creador es propietario (ASSUMPTION: solo admins de plataforma crean organizaciones) |
| POST | `/organizations/personal` | admin plataforma + `Origin` | ADR-0035. Espacio «Personal» del administrador (organización propia, rol `owner`). Idempotente → `{organization, created}`. 409 si existe pero está desactivado. Auditoría `org.create` con `details.personal` |
| GET | `/organizations/{id}/members` | `members:read` | 404 si no eres miembro (también para admins de plataforma) |
| POST | `/organizations/{id}/members` | `members:manage` | `{email, role}`; el usuario debe existir |
| PATCH/DELETE | `/organizations/{id}/members/{user_id}` | `members:manage` | solo propietarios tocan propietarios; el último no se puede quitar |

## Developer (claves de API y uso)

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/organizations/{id}/api-keys` | `api_keys:manage` | sin secreto ni hash; incluye `status` (`active`, `expired`, `revoked`) |
| POST | `/organizations/{id}/api-keys` | `api_keys:manage` | `{name, expires_in_days?, scopes?, integration?}` (1–365; `scopes` entre `chat:write` y `conversations:read`, por defecto `chat:write`; `integration: "pld"` marca la clave de Python Learning Dashboard y solo admite `chat:write`, ADR-0055). La respuesta incluye `secret`: **única vez que se muestra**. 409 con 25 claves activas |
| DELETE | `/organizations/{id}/api-keys/{key_id}` | `api_keys:manage` | 204; revocación lógica e idempotente; 404 si la clave no es de esa organización |
| GET | `/organizations/{id}/usage?days=30` | `usage:read` | `days` 1–90. Por clave: peticiones, errores, tokens y coste. Solo cuenta lo que pasó por una clave |
| POST | `/v1/chat` | clave con `chat:write` | mismo cuerpo que `/chat` más `store` (por defecto `true`). Pasa por NEXARO SENTINEL (422 si bloquea). Respuesta uniforme (ADR-0054): `{request_id, conversation_id, answer, agent, model, routing, latency_ms, usage {input_tokens, output_tokens}}`; `request_id` repite `X-Request-ID` si el cliente lo envía. Con `store=false` no queda la conversación en NEXARO (`conversation_id: null`; 422 si se envía `conversation_id`); no cambia el registro de uso por clave. Las conversaciones guardadas quedan marcadas con la organización de la clave. Contrato con Python Learning Dashboard: `contracts/fixtures/pld-service-chat-v1.json` |
| GET | `/v1/conversations?limit=50` | clave con `conversations:read` | solo conversaciones creadas con claves de la organización (1–100) |
| GET | `/v1/conversations/{id}` | clave con `conversations:read` | 404 si no es de esa organización (incluye el chat web) |

Sin el permiso: 403. Cada clave admite 60 peticiones por minuto (`API_KEY_REQUESTS_PER_MINUTE`); al superarlo, 429 con `Retry-After`. Ver [ADR-0011](docs/decisions/0011-api-key-scopes-and-read-api.md).

Permisos: `api_keys:manage` y `usage:read` los tienen propietario y administrador de la organización.

```bash
curl -X POST http://127.0.0.1:8001/api/v1/chat \
  -H "Authorization: Bearer TU_CLAVE" -H "Content-Type: application/json" \
  -d '{"message": "Hola"}'
```

## Documentos

Bajo `/organizations/{id}/documents`. Lectura: `documents:read` (todos los roles); escritura: `documents:write` (propietario, administrador, miembro). Texto plano y PDF con texto. Ver [ADR-0012](docs/decisions/0012-documents-lexical-search.md).

| Método | Ruta | Notas |
|---|---|---|
| GET | `/documents` | lista con `chunk_count` y `limits` |
| POST | `/documents` | `{title, content, source?, mime_type?}`. 422 vacío, 413 más de 200 000 caracteres, 409 duplicado o 100 documentos |
| POST | `/documents/pdf?title=&source=` | cuerpo binario `Content-Type: application/pdf` (límite `MAX_BODY_BYTES`, 2 MiB por defecto). 415 otro tipo, 413 más de 300 páginas o 200 000 caracteres, 422 PDF no válido, cifrado o sin texto (escaneado; no hay OCR), 409 duplicado. Ver [ADR-0018](docs/decisions/0018-pdf-documents.md) |
| POST | `/documents/from-file/{file_id}` | copia a Conocimiento el texto de un archivo **propio** del almacenamiento común (TXT, Markdown, CSV, JSON o PDF); `documents:write`. 404 si el archivo no es tuyo. El documento guarda `file_id` y sobrevive al borrado del archivo ([ADR-0030](docs/decisions/0030-common-file-storage.md)) |
| DELETE | `/documents/{doc_id}` | 204; borrado lógico, elimina sus fragmentos; 404 si no es de esa organización |
| GET | `/documents/search?q=&limit=5` | fragmentos por relevancia: `{results[{document_id, title, ordinal, snippet, score}], mode}`. `mode` es `hybrid` (BM25 + semántica fusionadas por RRF; `score` es la puntuación RRF) o `lexical` (BM25; `score` es BM25). Híbrida solo con `EMBEDDING_MODEL` y fragmentos indexados (ADR-0058) |
| POST | `/documents/ask` | `{question}` → `{answer, sources}`. Misma recuperación que `/search`. Sin fragmentos relevantes no consulta al modelo |

Al crear un documento (texto, PDF o desde archivo) se indexan sus fragmentos en segundo plano si la búsqueda semántica está activa; la respuesta no espera al modelo.

**Documentos de proyecto (ADR-0059).** Crear con `project_id` (en el cuerpo JSON, o `?project_id=` en `/documents/pdf` y `/documents/from-file/{file_id}`). Debe ser un proyecto propio cuya organización de documentos sea esta; si es ajeno, inexistente o de otra organización, 404 «Proyecto no encontrado». El documento sigue siendo de la organización (mismos permisos y aislamiento). `GET /documents?project_id=` filtra y cada documento lleva `project_id`. En una conversación de un proyecto con documentos, el chat busca solo en ellos; sin documentos de proyecto, en toda la organización. El proyecto de un documento no se cambia; borrar el proyecto deja sus documentos en la organización.

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/api/admin/knowledge/status` | admin | `{enabled, model, chunks, indexed, pending, other_model_vectors}`. Solo recuentos (ADR-0058) |
| POST | `/api/admin/knowledge/reindex` | admin + `Origin` | 202 `{status: "scheduled", model}`: calcula en segundo plano los vectores que falten. 409 si `EMBEDDING_MODEL` está vacío. Auditoría `knowledge.reindex` |

## Finanzas: gastos

Bajo `/organizations/{id}/expenses`. Solo propietario y administrador (`expenses:read` / `expenses:write`); otros roles reciben 403 y quien no es miembro, 404. Importes en **céntimos** (`amount_cents` incluye IVA; `vat_cents` es la parte de IVA). Ver [ADR-0013](docs/decisions/0013-finance-expenses.md).

| Método | Ruta | Notas |
|---|---|---|
| GET | `/expenses?start=&end=&category=&q=&limit=100&offset=0` | `expenses`, `total`, `total_cents`, `total_vat_cents` y `categories` usadas. Más reciente primero; `limit` ≤ 200 |
| POST | `/expenses` | `{spent_on, description, amount_cents, category, vat_cents?, vendor?}`. 422 si importe ≤ 0, IVA > importe o fecha fuera de 2000-01-01…mañana |
| PATCH | `/expenses/{id}` | cambios parciales; `vendor: null` lo borra; 404 si no es de esa organización |
| DELETE | `/expenses/{id}` | 204; borrado lógico |
| GET | `/expenses/summary?month=AAAA-MM` | total, IVA, número, `by_category` y `history` de 6 meses |
| GET | `/expenses/export.csv?start=&end=&category=` | CSV `;` con coma decimal y BOM; auditado |

## Biblioteca de prompts

Bajo `/organizations/{id}/prompts`. `prompts:read` (todos los roles) y `prompts:write` (propietario, administrador y miembro); quien no es miembro recibe 404. Ver [ADR-0025](docs/decisions/0025-prompt-library.md).

| Método | Ruta | Notas |
|---|---|---|
| GET | `/prompts?q=&category=&tag=&limit=100&offset=0` | `items`, `total` y `categories`. `limit` ≤ 200 |
| POST | `/prompts` | `{name, category, user_template, description?, tags?, system_prompt?, variables?}`. 422 si la plantilla usa variables no declaradas o un nombre de variable no es un identificador |
| GET / PATCH / DELETE | `/prompts/{pid}` | PATCH crea una versión nueva (`changelog` opcional); DELETE borra también el historial |
| GET | `/prompts/{pid}/versions` | Versiones, la más reciente primero |
| POST | `/prompts/{pid}/versions/{n}/restore` | Crea una versión nueva con el contenido de la `n` |
| POST | `/prompts/{pid}/render` | `{values}` → `{message}` listo para `POST /api/chat`. No llama al modelo. 422 si faltan variables o el mensaje supera el máximo del chat |
| POST | `/prompts/install` | `{catalogue_id}`; idempotente (`installed_now`) |
| GET | `/api/prompt-catalogue?category=` | Catálogo de solo lectura; requiere sesión |

## Administración de plataforma

| Método | Ruta | Acceso | Notas |
|---|---|---|---|
| GET | `/admin/users` | admin | Incluye `mfa`, `totp`, `passkeys`, `last_login_at` y `active_sessions` (ADR-0056). Nunca hashes ni secretos |
| GET | `/admin/iam?days=14` | admin | Cuentas (activas, bloqueadas, pendientes, con y sin MFA, administradores protegidos), factores, sesiones activas, eventos de seguridad del periodo y política efectiva |
| PATCH | `/admin/settings/mfa` | admin + reauth | `{required_all}`: exige MFA a toda la plataforma. Auditado (`admin.mfa_policy`) |
| GET | `/admin/users/{id}/sessions` | admin | Sesiones activas del usuario (sin tokens) |
| POST | `/admin/users/{id}/sessions/revoke` | admin | `{reason}`. Nunca sobre uno mismo. Auditado (`admin.sessions_revoke`) |
| POST | `/admin/users/{id}/mfa/reset` | admin + reauth | `{reason}` (≥10 caracteres). Quita TOTP, passkeys y códigos de **otro** usuario y cierra sus sesiones. Sobre uno mismo → 403. Auditado (`admin.mfa_reset`) y avisado por correo |
| POST | `/admin/users` | admin | crea siempre rol `user`; clave mínima obligatoria |
| POST | `/admin/users/{id}/approve` · `/reject` | admin | |
| PATCH | `/admin/users/{id}/active` | admin | no sobre uno mismo; protege al último admin |
| PATCH | `/admin/settings/registration` | admin | abre/cierra el registro público |
| GET | `/admin/integrations/pld?days=7` | admin | integración con Python Learning Dashboard (ADR-0055): `enabled`, `connection` (`no_key`, `idle`, `ok`, `failing`), `keys` (sin secreto), `totals` (peticiones, correctas, fallos, rechazos, `error_rate`, latencia media/máxima, tokens, `last_ok_at`, `last_error_at`, `prompts_blocked`), `models`, `failures` por motivo, `daily`. `days` 1–90. Sin texto de conversaciones |
| PATCH | `/admin/integrations/pld` | admin + `Origin` | `{enabled}`. Desactivada, `/api/v1/chat` responde 503 a las claves de PLD (las demás no cambian). Queda en auditoría |
| GET | `/admin/audit` | admin | filtro `action`, `limit` |
| GET | `/admin/security?days=14` | admin | `days` 1–90. Resumen derivado de la auditoría: totales (accesos fallidos y correctos, denegaciones, bloqueos), serie diaria sin huecos, 5 IP con más fallos, incidencias por tipo y las 10 últimas. Sin correos, seudónimos ni `details` |
| GET | `/admin/models` | admin | rutas del gateway: `provider`, `model`, `cloud`, `healthy`, `circuit` (`closed`/`open`/`half_open`), `consecutive_failures`, `installed_models` (Ollama: nombre, tamaño, parámetros, cuantización; `null` si no responde) y `model_installed` |
| POST | `/admin/models/pull` | admin | ADR-0033. Cuerpo `{"model": "phi4-mini"}` (mismo formato que el modelo del chat). SSE: `start`, `progress` (`status`, `total`, `completed` en bytes cuando Ollama los da), `done` o `error`. Una descarga a la vez (si hay otra, primer evento `error`). Cerrar la petición corta la descarga. Auditado (`admin.model_pull`) |
| DELETE | `/admin/models?name=…` | admin | ADR-0033. Desinstala de Ollama. 409 si es un modelo de las rutas configuradas, 404 si no está instalado. Auditado (`admin.model_delete`) |
| GET | `/admin/models/registry?days=7` | admin | Registro de modelos (APEX A3), `days` 1-90. `{days, details_available, models[{name, installed (null si su proveedor no lista), configured, cloud, loaded (null si no se sabe), parameter_size, quantization, size_bytes, context_length, capabilities, family, usage[{provider, model, requests, ok, errors, denied, error_rate, avg_latency_ms, avg_ttft_ms, avg_tokens_per_second, latency_samples, tps_samples, last_used_at}]}]}`. Contexto y capacidades los declara Ollama (`/api/show`); el uso sale de `model_usage`. `error_rate` = errores / (correctas + errores): los rechazos por política no cuentan. Nada se estima |
| GET | `/admin/status` | admin | panel de operaciones (OPERATIONS.md): `backend`, `ollama` (estado, modelo, `model_ready`, rutas, `loaded {status: ok/unreachable/unsupported, models[{name, size_bytes, vram_bytes, expires_at, parameter_size}]}` de Ollama `/api/ps`), `database` (`quick_check`, versión del esquema, tamaño), `agents`, `system` (CPU, memoria del contenedor por cgroups, disco del volumen), `requests` (total por clase, latencia p50/p95, últimos 5xx con `request_id`), `generations {active, limit, per_user_limit}`, `generation_last_24h` y `backups` (`ok`, `stale` > 26 h, `failed`, `never`, `not_configured`) |
| GET | `/admin/usage` | admin | uso de modelos por proveedor/modelo (`days`, máx. 365), coste del mes, `inference`: medias de primer token, carga, lectura del prompt, total, tokens/s y cargas en frío, y `by_experience` (ADR-0029): peticiones, errores, tokens y latencia media por experiencia (`chat`, `api`, `writing`, `datalab`, `knowledge` o `sin atribuir`) y agente base |

## Control Center (ADR-0052)

Endpoints bajo `/api/control`, solo administradores, con límite por administrador
(`CONTROL_REQUESTS_PER_MINUTE`). Las escrituras exigen `Origin` y quedan en la auditoría; parar,
reiniciar y apagar exigen además `confirm: "CONFIRMAR"`. Tabla completa, parámetros y códigos de
respuesta en [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md#9-api).

| Método | Ruta |
|---|---|
| GET | `/control/overview`, `/control/services`, `/control/services/{name}/events` |
| GET | `/control/metrics?range=1h\|6h\|24h\|7d`, `/control/thresholds`, `/control/alerts?status=` |
| PUT | `/control/thresholds/{key}` |
| POST | `/control/alerts/{id}/acknowledge` |
| GET | `/control/logs`, `/control/logs/export` |
| GET | `/control/ai`, `/control/agents`, `/control/backups`, `/control/security` |
| POST | `/control/backups/{name}/verify` |
| GET | `/control/system`, `/control/system/stats` |
| POST | `/control/system/actions` |

## Códigos

400 operación no permitida (p. ej. sobre uno mismo o el último admin), 401 sin sesión o clave no válida
(mismo mensaje para clave inexistente, revocada o caducada), 403 origen/rol/permiso/registro cerrado,
404 recurso ajeno, 409 conflicto (correo o identificador duplicado, límite de claves), 422 validación
(también cuando la política del gateway rechaza la entrada), 429 limitación de intentos, 500/502/503/504
fallos de IA (ver abajo).

### Errores de IA (ADR-0039)

Las rutas internas responden `detail: {code, message}`; el evento SSE `error` lleva los mismos campos;
`/api/v1` mantiene `detail` como texto (el `message`). Nunca incluyen URLs internas ni el texto del
proveedor: eso queda en el log del gateway (`ai error provider=… model=…` con `error_kind`, `detail`,
`provider_status`, `latency_ms`).

| HTTP | `code` | Causa |
|---|---|---|
| 422 | — (`detail` texto) | modelo no descargado (Ollama 404) o rechazo de la política |
| 504 | `model_timeout` | el modelo no respondió en `AI_TIMEOUT_SECONDS` (no se reintenta) |
| 503 | `model_out_of_memory` | Ollama no tiene memoria para cargar el modelo |
| 503 | `provider_unavailable` | no se puede conectar con Ollama (se reintenta `AI_MAX_RETRIES`) |
| 502 | `provider_error` | Ollama respondió con otro error o una respuesta no válida |
| 500 | `internal_error` | fallo inesperado |
| SSE | `incomplete_response` | el flujo terminó sin `done` |

Lectura de ofertas por enlace (`/career/applications/from-url`): 422 con `detail: {code, message}`,
`code` ∈ `url_invalid`, `url_forbidden` (dirección interna, SSRF), `url_blocked` (401/403/429),
`url_captcha` (verificación antibots), `url_not_found`, `url_unreachable`, `url_timeout`,
`url_too_large`, `url_empty`, `url_unreadable`.
