# Changelog

## [Sin publicar] — rama `feat/agents-devops-architect` (ADR-0022)

### Añadido
- **Agentes `devops` y `architect`** en el chat, los agentes personales y la API. Son perfiles: consultan
  documentos con permiso, pero no ejecutan comandos ni despliegan.
- **`productivity`** planifica por hitos y documenta proyectos cuando se le pide.

### Corregido
- La autodescripción del asistente decía que había siete perfiles; ahora los nombra todos.

## [Sin publicar] — rama `fix/apex-os-2-m1-stabilization` (APEX OS 2.0, hito 1: estabilización)

### Seguridad
- **Copias:** `IAM_TOTP_ENCRYPTION_KEY` se guardaba en claro en `env.redacted` y `container.json`. Ahora
  se redacta toda variable `*_KEY`. Las copias anteriores pueden contenerla: BACKUP_RESTORE.md.
- **Claves de API:** cinco claves erróneas desde una IP ya no bloquean las claves válidas de esa IP.
- **Registro:** límite de solicitudes por IP (el mismo umbral que el acceso).
- **Adjuntos del chat:** no pueden cerrar su delimitador con mayúsculas o espacios.

### Corregido
- `/api/chat/stream` devuelve 422 con el motivo, como `/api/chat`, cuando se bloquea un adjunto
  (antes, 500).
- `compose.yaml` pasa al backend `EMBEDDING_MODEL`, `MCP_SERVERS`, `NEXARO_ROUTER_QUALITY_FILE` y
  `CONTROLLER_ACTION_TIMEOUT`: antes el `.env` no tenía efecto. Un test impide olvidar otra.
- Con la clave TOTP perdida, verificar responde 503 con la salida posible (antes, 500), y un código de
  recuperación permite quitar la app autenticadora. La copia avisa si la clave vive solo en el volumen.
- Subir un archivo ya no detiene el resto de peticiones mientras espera a la base de datos.

## [Sin publicar] — rama `fix/executor-client-early-rejection`

### Corregido
- Si el ejecutor o el controller rechazan la conexión por uid antes de recibir toda la petición, el
  cliente informa «prohibido» en vez de «no disponible». El acceso ya se denegaba en ambos casos.

## [Sin publicar] — rama `feat/pld-integration-admin` (ADR-0055)

### Añadido
- **Control Center › IA y modelos › Integraciones:** estado de la conexión con Python Learning Dashboard, claves,
  peticiones, tasa de error, latencia, tokens, uso por modelo, fallos y respaldos por motivo,
  serie diaria y bloqueos de SENTINEL. Todo agregado y sin texto de conversaciones.
- **Interruptor de la integración** (con confirmación y auditoría): desactivada, las claves de
  PLD reciben 503 y las demás claves no cambian.
- **Claves de API con «Uso: Python Learning Dashboard»** (migración 0024). Solo admiten
  `chat:write`.
- Los bloqueos de SENTINEL en `/api/v1/chat` quedan en auditoría (`api.prompt_blocked`), sin el
  mensaje.


## [Sin publicar] — rama `feat/pld-service-integration` (ADR-0054)

### Añadido
- **Agente `milo`**: tutor de Python Learning Dashboard. Reglas del tutor más las de PLD (el
  contexto de la lección son datos, nunca da por aprobado un ejercicio). Sin herramientas.
- **`/api/v1/chat` con `store=false`**: responde sin guardar la conversación en NEXARO.
- **Respuesta uniforme en `/api/v1/chat`**: `request_id` (repite `X-Request-ID`), `model`,
  `routing`, `latency_ms` y `usage`.
- Fixture de contrato `contracts/fixtures/pld-service-chat-v1.json`, compartida con PLD.

### Seguridad
- **`/api/v1/chat` pasa por NEXARO SENTINEL**, igual que el chat web. Antes, una clave de API
  permitía enviar al modelo mensajes que el chat web bloquea.

## [Sin publicar] — rama `feature/nexaro-capabilities-3.0` (NEXARO AI 3.0, fases 1, 2, 2.1 y 3)

### Añadido
- **Valoración de respuestas** (ADR-0057): útil / no útil y motivo cerrado bajo cada respuesta.
  - Solo el dueño de la conversación; 404 indistinguible para lo ajeno; sin texto libre.
  - Informe «Calidad percibida» por modelo y agente para administradores, con umbral de muestra.
  - No cambia el NEXARO Router automáticamente: la señal sirve para decidir.
- **Migración 26:** `messages.model` (modelo que respondió) y tabla `message_feedback`.
- **Auditoría y roadmap de capacidades 3.0** en `docs/capabilities-3.0/README.md`.
- **Búsqueda híbrida en documentos** (ADR-0058, NEXARO Knowledge, fase 2).
  - BM25 + similitud semántica con embeddings locales de Ollama, fusionadas por RRF.
  - Se activa con `EMBEDDING_MODEL` (recomendado `bge-m3`); vacío = solo BM25, como antes.
  - Indexado en segundo plano al subir y «Indexar lo pendiente» en Control Center → IA y modelos → Conocimiento.
  - `scripts/eval_retrieval.py`: recall@k y MRR de BM25 frente a híbrida con preguntas propias.
  - Dependencia nueva: `numpy` (similitud vectorial en milisegundos).
- **BM25 rápido** (P2.1, addendum de ADR-0058): índice invertido en memoria con los mismos
  resultados exactos que antes. p95 con 24 000 fragmentos: 1878 → 17 ms.
- **Documentos de proyecto** (ADR-0059, NEXARO Workspaces, fase 3). Migración 27: `documents.project_id`.
  - El chat de un proyecto con documentos busca solo en ellos (BM25 y semántica).
  - «Añadir al conocimiento» desde los archivos del proyecto; tarjeta «Conocimiento del proyecto».
  - Son documentos de la organización del proyecto: mismos permisos y aislamiento.

### Corregido
- La caché de vectores de la fase 2 podía quedar obsoleta al borrar el último documento y subir
  otro del mismo tamaño (SQLite reutiliza los rowid). La versión pasa a ser (creados, borrados).

### Cambiado
- `POST /api/chat/stream`: la respuesta se guarda antes del evento `done`, que ahora lleva `message_id`.
- `GET /documents/search` devuelve `mode` (`hybrid` | `lexical`); en modo híbrido `score` es RRF.

## [Sin publicar] — rama `feature/tailscale-private-network` (ADR-0053)

### Añadido
- **NEXARO Private Network** en el Control Center (`#/control/red`), en solo lectura.
  - Pestañas: estado de Tailscale y de Serve, dispositivos, servicios, diagnóstico, seguridad y
    plan de activación con el puerto real.
  - Alertas: Funnel activo, Serve mal dirigido, Ollama expuesto, URL privada caída, equipos no
    reconocidos y agente sin actualizar.
- `remote_access.ps1`:
  - acciones `snapshot`, `install-task` y `uninstall-task`, con un agente de lectura cada minuto;
  - diario `operations.jsonl`.

### Corregido
- `remote_access.ps1` publicaba siempre `127.0.0.1:8001`. En el ThinkPad, ese puerto es otro
  servicio; ahora el puerto se detecta y `enable` comprueba antes que es el de NEXARO.
- Funnel se detecta en el JSON de `tailscale serve status`, no buscando texto.
- `REMOTE_ACCESS.md` usaba rutas antiguas (`C:\Users\pc\NEXARO-PERSONAL-AI-`).

## [Sin publicar] — rama `feat/control-center` (ADR-0052)

### Añadido
- **NEXARO Control Center** (`#/control`): una sola vista de administración con navegación interna.
  - Secciones: Resumen, Alertas, Infraestructura, Rendimiento, Logs, IA y modelos, Agentes,
    Backups, Sistema, Seguridad, Usuarios y Auditoría.
  - Actualización automática configurable; escritorio y móvil.
- **Monitorización:** muestreo periódico (`CONTROL_SAMPLE_SECONDS`) de CPU (cgroup), memoria,
  disco, peticiones, latencia, 5xx y generaciones; series de 1 h a 7 días con umbrales.
- **Alertas** INFO, WARNING y CRITICAL: deduplicadas, reconocibles, con histéresis, escalado e
  historial. Umbrales editables y auditados.
- **Logs:** búfer en memoria del backend y logs de contenedores, redactados, con filtros,
  correlación por `request_id` y exportación auditada.
- **Servicio `controller`** (perfil `control`): el único con acceso a Docker. Lista cerrada de
  servicios, un cerrojo, timeouts, verificación del estado real, fallos parciales, diario propio y
  página de recuperación local con token para arrancar la plataforma con el backend apagado.
- **API** `/api/control/*` (solo administradores, límite por administrador). Migración 24.
- Documentación: `docs/CONTROL_CENTER.md`.

### Cambiado
- `#/admin` y `#/security` redirigen al Control Center; el menú de usuario tiene una sola entrada.
- `#/models` ya no duplica el estado de las rutas del gateway: enlaza al Control Center.
- Los avisos de administración enlazan a las secciones del Control Center.

## [Sin publicar] — rama `feat/backup-agent-workspaces`

### Añadido
- **Los workspaces de agentes entran en todas las copias de seguridad** (decisión del 2026-12-07).
  - `backup_nexaro.ps1` guarda el volumen en `workspaces.tar.gz` y lo anota en el manifiesto.
  - `verify_backup.ps1` comprueba que el archivo es seguro y coincide con el manifiesto.
  - `restore_nexaro.ps1` lo restaura sin borrar lo existente, que se mueve a `.replaced-<fecha>/`.
- **Política de borrado** (decisión del 2026-12-07): al eliminar un proyecto no se borra su workspace.

## [Sin publicar] — rama `feat/agent-runtime-executor` (APEX M3, opción B)

### Añadido
- **Servicio `executor`** en compose, perfil `agents`.
  - Aislamiento: sin red, uid 10002, sin acceso al volumen de datos, raíz de solo lectura y sin capacidades.
  - En cada ejecución, Landlock limita el acceso a su propio workspace. Al arrancar, el servicio comprueba su propio sandbox y, si algo falla, no ejecuta nada (ADR-0051, `docs/security/AGENT_EXECUTOR.md`).
- **`POST /api/projects/{id}/executions`** con dos operaciones tipadas, `python.run` y `python.unittest`.
  - Cada ejecución consume una aprobación de M2 para esa operación exacta.
  - El backend nunca crea procesos: delega en el ejecutor por un socket Unix.
- **`GET /api/agent/execution`**: indica si la ejecución está activada y muestra la comprobación de sandbox del ejecutor.
- **Variables nuevas**, con la ejecución desactivada por defecto: `AGENT_EXECUTION_ENABLED` (por defecto `false`), `AGENT_EXECUTOR_SOCKET`, `AGENT_EXECUTION_TIMEOUT_SECONDS` y `AGENT_EXECUTION_MAX_OUTPUT_BYTES`.

### Cambiado
- **Workspaces:** pasan a su propio volumen (`/workspaces`), con permisos 0770/0660 y raíz 0710, compartidos con el ejecutor por el grupo 10001.

## [Sin publicar] — rama `feat/agent-runtime-execution` (APEX M3)

### Añadido
- `products/agent_runtime/process.py`: ejecución acotada de procesos. Sin shell y con entorno limpio. La salida se lee en streaming con un tope por flujo. Al vencer el plazo, se mata todo el grupo de procesos. Límites del kernel para CPU, memoria, tamaño de archivo y descriptores (hallazgo R3 de la PR #93).
- No hay endpoint ni herramienta que la use: la ejecución sigue desactivada hasta tener un sandbox (`docs/security/AGENT_EXECUTION.md`).

## [Sin publicar] — rama `feat/topic-aware-model-routing` (PR #129)

### Cambiado
- **NEXARO Router elige modelo por temática en cada mensaje** (ADR-0049, sustituye a ADR-0047).
  - Ocho temáticas, con confianza, mensajes ambiguos y tareas mixtas.
  - La puntuación tiene en cuenta el coste de cambiar de modelo a mitad de conversación.
  - El historial se envía siempre completo al modelo elegido.

### Añadido
- Inventario de modelos para el router: lo declarado por el fabricante y lo medido (cargado, parámetros, contexto, velocidad observada, en pausa). `GET /api/router/models` y tarjeta en Modelos.
- **Respaldo por modelo** del router, solo antes de emitir contenido, con cortacircuitos por modelo. Una elección manual nunca se sustituye.
- Preferencias por temática y opción de desactivar el respaldo en el selector de modelo. Bajo cada respuesta, el detalle de la decisión (temática, confianza, motivo, respaldo, descartados).
- Variables `NEXARO_ROUTER_MODEL_<TEMÁTICA>` para las 8 temáticas, y `NEXARO_ROUTER_WEIGHTS`, `NEXARO_ROUTER_CONFIDENCE_THRESHOLD`, `NEXARO_ROUTER_MAX_PARAMS_B` y `NEXARO_ROUTER_QUALITY_FILE`.
- Port Rust completo con las mismas reglas, fixtures generados desde Python, fuzz diferencial en CI y benchmark (`docs/development/ROUTER.md`).

### Corregido
- `compose.yaml` no pasaba `NEXARO_ROUTER_MODEL_*` al contenedor: esas variables del `.env` no tenían efecto.
- Falsos positivos del clasificador de la primera versión de la PR. Ahora se clasifican bien:
  - «inyección de dependencias» (antes salía como ciberseguridad);
  - una «función» matemática (antes, programación);
  - un «email sobre el bug» (antes, programación).

## [Sin publicar] — rama `security/hardening`

### Seguridad (ADR-0040, informe en `docs/security/HARDENING_2026-11-30.md`)
- **CSRF en dos capas:** además de la comprobación de cada ruta, un filtro global rechaza con 403 todo POST/PUT/PATCH/DELETE en `/api/` sin un `Origin` permitido (`/api/v1`, con clave de API, queda fuera). Test que recorre todas las rutas.
- **Docker respeta el `.env` en modo y límites de seguridad:** `NEXARO_ENV`, ritmo y concurrencia del chat, tamaños de cuerpo y archivos, entrada/salida del modelo, nivel de log y Obsidian, con los mismos valores por defecto que `Settings`. La nube nunca se pasa al contenedor local. **Con `NEXARO_ENV=production` el contenedor exige `COOKIE_SECURE=true` y orígenes https.**
- **CI:** acciones de GitHub fijadas por SHA y Dependabot semanal (acciones, pip, imagen base, herramientas de test).

## [Sin publicar] — rama `fix/ai-error-diagnostics`

### Corregido
- **«Error al consultar el servicio de IA» ocultaba la causa real** (ADR-0039). Modelo no descargado, falta de memoria, tiempo agotado, Ollama caído y error HTTP salían con el mismo mensaje y no se registraba nada. Ahora cada causa tiene su código y mensaje (`detail: {code, message}`, evento SSE `error` con `code`) y el gateway registra cada intento (proveedor, modelo, causa, estado HTTP de Ollama, latencia; nunca el prompt).
- El proveedor Ollama distingue 404 (modelo no descargado → 422 con mensaje claro), errores de memoria (`model_out_of_memory`, 503) y otros estados HTTP; antes todo era «respuesta no válida».
- **`AI_TIMEOUT_SECONDS`, `AI_MAX_RETRIES`, `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE` y `CAREER_*` del `.env` no llegaban al contenedor**: Compose solo pasa las variables listadas en `environment`. Ahora sí (con los mismos valores por defecto).
- Los modelos de razonamiento (deepseek-r1, qwq) devolvían su bloque `<think>` dentro de la respuesta y rompían la lectura de los formatos por líneas (Empleo, Fábrica): se elimina en las respuestas no en streaming.

### Añadido
- Empleo: estado de espera con fase y segundos, errores diferenciados con «Reintentar» y, si la web no se deja leer, «Pegar el texto» conservando el enlace. Detección de páginas CAPTCHA/antibots (`url_captcha`) y códigos estables para cada fallo de lectura.
- Chat: el asistente sabe que no abre enlaces (no inventa su contenido) y, si el mensaje lleva uno, se ofrece «Analizar el enlace en Empleo» con el enlace ya puesto.

## [Sin publicar] — rama `feat/career-assistant`

### Añadido
- **Career Assistant, fase 1** (ADR-0037), experiencia «Empleo» (`#/career`): perfil profesional persistente (datos, preferencias y elementos citables: experiencia, formación, certificaciones, competencias, idiomas y proyectos), ofertas pegadas como texto, datos y requisitos que la IA propone y la persona revisa, veredicto por requisito con evidencias del perfil pedido por lotes, y puntuación de encaje **calculada por código** (algoritmo v1 con topes por obligatorios sin acreditar y condiciones duras) con fortalezas, transferibles, carencias, riesgos y recomendación. Seguimiento con 12 estados e historial. Exportar (JSON) y borrar todos los datos. API `/api/career` (16 rutas, solo del propietario). Migración 21 (`career_*`) en SQLite y PostgreSQL.
- Si hay proveedores en la nube habilitados, cada llamada del asistente de empleo exige confirmación (`allow_cloud`): el perfil y las ofertas son datos personales.
- **Importar perfil (JSON)** desde la interfaz: formato propio o el de «Exportar», sin duplicar elementos y todo o nada (`POST /api/career/profile/import`).
- **Pendiente de verificar** en cada elemento del perfil: se guarda, pero nunca llega al modelo ni sirve como evidencia hasta confirmarlo.
- **Ofertas desde su enlace** (ADR-0038): NEXARO lee la página una vez (sin sesión ni JavaScript), con defensa SSRF (solo IP públicas, puertos 80/443, IP real comprobada tras conectar y en cada redirección), extrae el JobPosting de schema.org sin IA y lanza la propuesta de la IA, que solo rellena campos vacíos. `POST /api/career/applications/from-url`. Variables `CAREER_URL_FETCH_ENABLED`, `CAREER_FETCH_TIMEOUT_SECONDS`, `CAREER_FETCH_MAX_BYTES`.
- Revisión de seguridad e integridad (CodeRabbit): la lectura por enlace conecta a la IP ya comprobada (contra DNS rebinding no se envía nada a una IP interna), aplica un plazo total y limita el tamaño también al descomprimir (bombas gzip); el análisis guardado exige la huella de los requisitos revisados (`requirements_revision`) y se rechaza si se sustituyeron; la importación valida `needs_verification` (booleano estricto) y las claves (`key`/`related`, sin duplicados) antes de escribir; el texto pendiente no puede abrir otra sección en el contexto profesional.
- **Contexto profesional en Writing** generado con el perfil, sin IA, con reglas de uso y lo pendiente aparte; se actualiza con versiones (`POST /api/career/profile/document`). Migración 22.

## [Sin publicar] — rama `fix/account-menu`

### Corregido
- **El menú de la cuenta salía aplastado (10 px) y no dejaba ver «Cerrar sesión».** `.menu` fijaba `top`/`right` y la colocación hacia arriba del menú añadía `bottom`/`left`: el panel quedaba entre ambos. Cada colocación fija ahora sus cuatro lados y el menú de cuenta usa casi toda la altura de la pantalla. Prueba en navegador real (1440, 1366 y 390 px) que mide el menú y comprueba que el botón recibe el clic; también para el menú Exportar de Writing.

## [Sin publicar] — rama `feat/model-registry`

### Añadido
- **Registro de modelos** (APEX A3) en Administración → Modelos: por cada modelo instalado o usado, ventana de contexto y capacidades que declara Ollama, si está en memoria, y lo medido en NEXARO en los últimos 7 días (peticiones, porcentaje de fallos, tiempo medio de respuesta, tokens/s). `GET /api/admin/models/registry`.

## [Sin publicar] — rama `docs/apex-audit`

### Añadido
- **APEX, fase 0** (`docs/APEX/`): auditoría del repositorio, arquitectura objetivo, hoja de ruta por hitos y estado.
- **Operaciones:** modelos cargados en memoria en Ollama (`/api/ps`) y generaciones en curso frente al límite (`GET /api/admin/status`: `ollama.loaded`, `generations`).

### Corregido
- Las generaciones caducadas ya no cuentan como «en curso».

## [Sin publicar] — rama `feat/software-factory`

### Añadido
- **Fábrica de software, fase 1** (ADR-0036), experiencia «Fábrica» (`#/factory`): encargos de clientes con brief, requisitos y desglose de trabajo en horas que la IA propone y la persona elige, presupuesto calculado por código (tarifa, imprevistos e IVA, al céntimo) y propuesta comercial como documento de Writing en el proyecto del encargo. API `/api/factory/engagements` (8 rutas, solo del propietario). Migración 20 (`factory_*`). Variables `FACTORY_VAT_PERCENT`, `FACTORY_HOURLY_RATE` y `FACTORY_CONTINGENCY_PERCENT`.

## [Sin publicar] — rama `feat/admin-personal-space`

### Añadido
- **Espacio «Personal» del administrador** (ADR-0035): si un administrador sin organizaciones abre la Biblioteca de prompts, Conocimiento, Finanzas o Desarrollador, NEXARO crea su organización «Personal» (propietario) y la función se abre directamente. `POST /api/organizations/personal`, idempotente y auditado. Los usuarios normales no cambian.

## [Sin publicar] — rama `feat/prompt-catalogue-es`

### Cambiado
- **Catálogo de la Biblioteca de prompts en español**: los 100 prompts reescritos con un rol y un método concretos para cada uno, variables propias (antes las seis mismas en todos), reglas comunes (no inventar, marcar supuestos) y, en Ciberseguridad, uso solo autorizado con detección y mitigación. Categorías en español. Los identificadores no cambian; los prompts ya instalados en una organización no se modifican (son copias).

## [Sin publicar] — rama `feat/natural-writing-engine`

### Añadido
- **NEXARO Natural Writing Engine** (ADR-0034) en Writing → Asistente → «Redacción natural»: análisis por reglas de patrones de redacción artificial (español e inglés), reescritura con 7 modos, 3 niveles, tono e idioma, comprobación de que no cambian cifras, fechas, enlaces, citas ni nombres, cambios marcados palabra a palabra, aplicar, copiar, regenerar y deshacer. Voz personal con muestras propias de Archivos. Usa el gateway (temperatura y NEXARO Router). `POST /api/writing/naturalize`; no guarda nada.

### Cambiado
- `complete_once` (Writing y Data Lab) admite temperatura, «router» y límite de salida, y devuelve el modelo que respondió y si la respuesta se cortó (claves nuevas; las respuestas de la API no cambian).

## [Sin publicar] — rama `feat/model-management`

### Añadido
- **Instalar y desinstalar modelos desde Administración → Modelos** (ADR-0033): nombre de la biblioteca de Ollama, confirmación, progreso real en GB, cancelar, errores claros (modelo inexistente) y desinstalar con confirmación. Solo administradores; una descarga a la vez; los modelos de la configuración no se pueden desinstalar. `POST /api/admin/models/pull` (SSE) y `DELETE /api/admin/models`, auditados.

## [Sin publicar] — rama `feat/local-integration` (apilada sobre `feat/experience-agents`)

Integración a mano del trabajo local (APEX, AI Router, temperatura, Learning Hub), sin `apply_patch.ps1` (ADR-0032).

### Añadido
- **Temperatura** opcional por mensaje (`temperature`, 0-2) en `/api/chat`, `/api/chat/stream` y `/api/v1/chat`; la aplica Ollama. Sin enviarla, la del modelo. Control en el panel del modelo.
- **NEXARO Router** (`model: "router"`, «Según la tarea»): clasifica el mensaje con reglas locales y elige un modelo instalado; si no hay uno preferido, usa el automático con sus respaldos. Evento SSE `routing` y campo `routing` (aditivos), `router` en `/api/models`, `NEXARO_ROUTER_MODEL_*`.
- **APEX, fase 1:** `POST /api/reasoning/plan` y `GET /api/reasoning/status`, planes deterministas de solo lectura.
- **Learning Hub** (`#/learning`, en Experiencias): curso de Python con lecciones, ejercicio, estado y notas personales; «Preguntar al tutor». Migración 19 `learning_progress` (SQLite y PostgreSQL); `/api/learning/*`.

### Corregido
- El borrador para el chat (biblioteca de prompts, Learning Hub) se perdía si la conversación recordada ya no existía.

## [Sin publicar] — rama `feat/experience-agents` (apilada sobre el PR #36)

### Añadido
- Writing y Data Lab usan el agente del proyecto con el mismo perfil que el chat: integrado, personal activo o de organización con `agents:run`, con sus instrucciones y su modelo; si ya no se puede usar, vuelven a su agente propio sin filtrar nada (ADR-0031). Writing muestra qué agente propone.

## [Sin publicar] — rama `feat/nexaro-chat-attachments` (apilada sobre el PR #35)

### Cambiado
- **Adjuntos del chat sobre el almacenamiento común** (ADR-0030, ampliación): el chat ya no convierte los adjuntos en documentos de una organización; los sube a `/api/files` (con progreso y cancelación) o los elige de Archivos sin duplicarlos, y el mensaje envía `file_ids`. Bandeja con nombre, tamaño, estado, quitar, reintentar y arrastrar y soltar. Los mensajes muestran sus adjuntos con descarga, también al reabrir la conversación.

### Añadido
- Migración 18 (SQLite y PostgreSQL): `message_files`, solo referencias (orden, si entró en el contexto, caracteres, motivo) con trigger de mismo dueño.
- `products/personal_ai/attachments.py`: resolución con el usuario de la sesión (404 si ajeno), extracción compartida con Conocimiento y bloque `<adjunto>` como datos no confiables con presupuesto (`CHAT_ATTACHMENT_MAX_CHARS`) dentro de `AI_MAX_INPUT_CHARS`.
- Evento `attachments` en el streaming (aditivo) y `attachments` en `/api/chat` y en cada mensaje de `GET /api/conversations/{id}`.
- `docs/architecture/chat-file-integration.md`.

## [Sin publicar] — rama `feat/nexaro-file-storage` (apilada sobre el PR #34)

### Añadido
- **Almacenamiento común de archivos** (ADR-0030): migración 17 (SQLite y PostgreSQL) con `files`, `file_blobs` (contenido una vez por SHA-256) y `documents.file_id`; servicio `nexaro_core/files`; API `/api/files` (subir, listar, metadatos, descargar como adjunto, renombrar, mover a proyecto, borrar) con tipos comprobados por contenido, cuota y auditoría; `FILE_MAX_BYTES` y `FILE_QUOTA_BYTES`.
- Vista **Archivos** (`#/files`) y en Experiencias.
- Data Lab: «Guardar en Archivos» y «Abrir desde Archivos» (el procesamiento sigue en el navegador). Writing: exportar «A Archivos (.md)». Proyectos: sección Archivos. Conocimiento: `POST /documents/from-file/{file_id}`.
- Auditoría de las tablas reservadas (`docs/architecture/reserved-tables.md`) y contrato en `tests/unit/test_reserved_tables.py`.

### Cambiado
- ADR-0028 revisada por ADR-0030 (persistencia de Data Lab).
- Writing avisa si falla el guardado automático al salir de la vista.

## [Sin publicar] — rama `feat/nexaro-ecosystem-integration` (apilada sobre el PR #33)

### Añadido
- Auditoría del ecosistema: `docs/architecture/integration-inventory.md` (inventario real clasificado) y `docs/architecture/ecosystem-integration.md` (mapa, flujos, contratos, fronteras de seguridad, pendientes y hoja de ruta). ADR-0029.
- **Atribución de uso** (migración 16, SQLite y PostgreSQL): `model_usage.experience`, `agent` y `project_id` (`chat`, `api`, `writing`, `datalab`, `knowledge`). `GET /api/admin/usage` añade `by_experience`; Administración lo muestra.
- Writing y Data Lab usan el contexto del proyecto (instrucciones, agente integrado y modelo) con el mismo ensamblador de prompt que el chat. `POST /api/datalab/analyze` acepta `project_id` opcional.
- Página del proyecto: documentos de Writing y «Nuevo documento» dentro del proyecto.
- Writing → **Guardar en Conocimiento** con el endpoint de documentos existente.
- Tests de integración entre experiencias y servicios compartidos y escenario de navegador del proyecto.

### Documentación
- `API.md`: sección de Writing y Data Lab (faltaba desde el PR #33) y `by_experience`.

## [Sin publicar] — rama `feat/nexaro-writing-datalab` (apilada sobre el PR #32)

### Añadido
- **Writing** (ADR-0028): migración 15 (SQLite y PostgreSQL) con triggers de mismo propietario; API `/api/writing` con versiones (restaurar crea una nueva) y `POST /api/writing/{id}/assist`. Editor Markdown con tipo, proyecto, contador, Ctrl+S, vista previa, exportación `.md`/`.txt` y asistente que propone sobre la selección o el documento: comparar, aplicar o descartar; nada se guarda sin el usuario.
- **Data Lab** (ADR-0028): CSV/TSV/JSON procesados en el navegador (no se suben ni se guardan): tipos, estadísticas, búsqueda y filtros, limpieza con deshacer, gráfico por columna y exportación CSV/JSON. `POST /api/datalab/analyze` recibe solo el resumen, que la interfaz enseña antes de enviarlo.
- `nexaro_api/assist.py`: llamada única al modelo con el guardián, la concesión y el gateway del chat.
- Tests: aislamiento de Writing, integración de Writing y Data Lab, inventario de rutas, E2E jsdom y escenarios en Chromium (incluida la matriz de resoluciones).

## [Sin publicar] — rama `feat/nexaro-ai-platform` (apilada sobre el PR #31)

### Añadido
- **Proyectos** (ADR-0027): migración 14 (SQLite y PostgreSQL) con aislamiento por propietario impuesto por triggers; API `/api/projects` y `PUT /api/conversations/{id}/project`; vistas Proyectos y detalle; nueva conversación dentro de un proyecto con su agente y modelo preseleccionados.
- **Contexto visible**: instrucciones del proyecto en el prompt (delimitadas y subordinadas); `start.context` en el streaming; panel «Contexto» en el chat (historial, proyecto, documentos, agente, modelo y proveedor local/nube). Los documentos siguen siendo opt-in.
- **Experiencias**: launcher `#/experiences` con búsqueda, fijadas en la barra lateral, ocultas y recientes; solo experiencias que funcionan hoy. Hoja de ruta de las pendientes en ADR-0027.
- Mover una conversación a un proyecto desde el menú del chat.

## [Sin publicar] — rama `feat/nexaro-studio-frontend` (PR #31)

### Añadido
- Vista **Modelos** (`#/models`): proveedor, modelo predeterminado, estado, respaldo y modelos instalados desde `GET /api/models`; para administradores, rutas del gateway (salud, cortacircuitos, fallos) desde `GET /api/admin/models`. Sin listas fijas.
- **Ajustes** en la navegación (`#/settings`; `#/profile` sigue funcionando).
- Barra lateral agrupada con iconos SVG, **contraíble** en escritorio (se recuerda; contraída por defecto entre 761 y 1050 px).
- Chat: botón **Copiar** en cada mensaje (texto original, no el HTML pintado).
- Panel: tarjeta de estado del servicio (`/api/health`, `/api/models`, `/api/agents`) y accesos rápidos.
- Tests de navegador: Modelos, barra contraída, copiar, Ajustes, pestañas de Administración y matriz 1920/1440/1366/768/390/360 sin desbordamiento.

- **Interfaz centrada en la conversación** (ADR-0026): el chat es la pantalla principal; barra lateral con nueva conversación, búsqueda, historial por fechas, Agentes y Biblioteca; cuenta y módulos secundarios abajo; cabecera con título, selector de modelo (Local/Nube, proveedor, tamaño, estado) y menú; composer redondeado con adjuntar, agente y enviar/detener; pantalla inicial con saludo y sugerencias que usan agentes reales.
- Adjuntar en el chat: guarda el archivo en los documentos de la organización (con aviso de visibilidad) y activa su consulta.
- Markdown: tablas y resaltado de sintaxis sin dependencias, con «Copiar» en cada bloque de código.
- `GET /api/models` incluye `cloud` (aditivo).
- Paleta blanco cálido / carbón cálido; colores de resaltado de código como tokens con contraste AA.

### Cambiado
- `tokens.css` es la única fuente de valores (primitivos con nombre + tokens semánticos); se eliminan los 85 `--studio-palette-NN` y la segunda definición de la paleta en `studio.css`.
- `studio.css` reescrita: sin gradientes, anillos decorativos ni glifos Unicode; tamaño mínimo de texto 11 px; campos a 16 px en móvil.
- El test de contraste WCAG resuelve `var()`/`light-dark()`: ahora valida los colores que se ven de verdad.

- Interfaz sin rasgos de plantilla: fuera las 26 etiquetas en mayúsculas sobre los títulos, los separadores «·», la monoespaciada decorativa, las cifras en tarjetas idénticas, los accesos rápidos del Panel y el descriptor «PRIVATE AI WORKSPACE». Carbón neutro (#181a18) en lugar de negro verdoso y lima menos fluorescente (#c4e46c); radios con jerarquía (4/6/10 px). Iconos en lugar de los glifos ✎ × +.
- Panel: cifras y gráfico en una sola tarjeta; cabecera reducida al periodo y la acción principal.
- Minimalista: un solo título por página (el h1 de la barra superior); página y tarjetas comparten fondo y se separan con borde fino, sin sombras; la barra lateral sigue el tema (gris muy claro en claro, carbón en oscuro); navegación sin encabezados de grupo; agente y modelo en una fila; ayudas solo cuando avisan; copiar aparece al pasar el ratón.

### Corregido
- Las pestañas de Administración se encogían a 0 px de alto (contenedor flex con scroll).
- Historial del chat relegado al final de la barra lateral: ahora tiene espacio propio con scroll.
- Formularios en línea desalineados cuando un campo tiene texto de ayuda.
- Contraste del acento en tema claro (`#6f9e38` → `#557b2c`, AA).
- El service worker no cacheaba `tokens.css` ni `studio.css`.
- `docs/design-system.md` había quedado truncado tras la paleta en el primer commit de esta rama; restauradas sus secciones.
- Las horas se mostraban en UTC (SQLite guarda `CURRENT_TIMESTAMP` sin zona): ahora en la hora local. Las fechas sin hora no se tocan.

## [1.0.0-rc] — rama `claude/nexaro-v1-consolidation-921fe0` (2026-11-23)

Detalle: [RELEASE_NOTES_V1.md](RELEASE_NOTES_V1.md).

### Seguridad
- Obsidian: el Vault solo lo leen administradores y `OBSIDIAN_ALLOWED_EMAILS` (antes, cualquier usuario autenticado); topes de tamaño de nota, de archivos recorridos y de peticiones por usuario; denegaciones auditadas.
- `POST /api/auth/password` y Perfil → Contraseña: cambio con la contraseña actual, revoca las demás sesiones, limitado y auditado.
- La interfaz se sirve con `Cache-Control: no-cache` (las actualizaciones llegan al navegador al momento).

### Añadido
- Copias de seguridad para Windows: `scripts/backup_nexaro.ps1`, `verify_backup.ps1`, `restore_nexaro.ps1`, `register_backup_task.ps1` y `test_backup_restore.ps1` (prueba completa en entorno temporal).
- Panel de operaciones: `GET /api/admin/status` y Administración → Operaciones.
- `scripts/smoke_isolated.ps1`: imagen candidata contra el Ollama real con datos temporales.
- Acceso remoto privado preparado: `scripts/remote_access.ps1` (Tailscale Serve, nunca Funnel).
- Tests de actualización desde cada versión anterior del esquema y de rechazo de bases de otras ramas.
- 2 casos de evaluación (agente de seguridad sin inventar vulnerabilidades; RAG con dos fragmentos).

### Cambiado
- `compose.yaml`: `NEXARO_PORT`, `ALLOWED_ORIGINS`, `COOKIE_SECURE`, `OBSIDIAN_ALLOWED_EMAILS` y `BACKUP_STATUS_PATH` configurables desde `.env` (mismos valores por defecto; el puerto sigue solo en 127.0.0.1).
- Versión 1.0.0 en `pyproject.toml` y en la API.

### Corregido
- Tests y `scripts/quality_eval.py` en Windows (codificación UTF-8).
- E2E del frontend en Windows (`NEXARO_E2E_PORT`; ya no «pasa» sin servidor).
- Móvil: pestañas de Administración desplazables, selector de agente de 44 px; service worker en cualquier contexto seguro (también `127.0.0.1`); manifest con `id` y `apple-touch-icon`.
- API.md: la sección de Obsidian estaba escrita con `\n` literales.

## [Sin publicar] — rama `refactor/nexaro-platform`

### Añadido
- Aislamiento estricto de conversaciones por usuario: acceso único con propietario en SQL, sin ids elegidos por el cliente (un id desconocido ya no crea conversación: 404 idéntico para inexistente, ajena u otro origen, también en streaming y en las respuestas bloqueadas), migración 13 `conversation_ownership` (renumerada al integrar la v1.0) (propiedad obligatoria e inmutable, sin tocar datos existentes), tests de seguridad (`docs/security/CONVERSATION_ISOLATION.md`).
- Biblioteca de prompts (ADR-0025): integra la Prompt Library del PR #2 como módulo. Migración 12 (`prompts`, `prompt_versions`, permisos `prompts:read`/`prompts:write`), API `/api/organizations/{id}/prompts` (CRUD, versiones, restaurar, `render`, `install`) y `/api/prompt-catalogue` (100 prompts de solo lectura), pantalla «Prompts» y «Usar en el chat», que deja el mensaje renderizado como borrador en el chat.
- Agentes de organización (ADR-0024): `/api/organizations/{org}/agents` con los mismos campos que los personales; los gestionan propietario y administrador (`agents:manage`), los usan propietario, administrador y miembro (`agents:run`). Aparecen en el selector del chat como «Nombre · Organización» y dejan de estar disponibles al salir de la organización. Migración 11: columnas nuevas en la tabla `agents`, sin borrar datos.
- Agentes personales (Fase 5): `/api/agents/custom` para crear, ver, editar, duplicar (nace desactivado), activar/desactivar y borrar; solo el propietario (404 para el resto). Parten de un agente predefinido, heredan sus reglas y como máximo sus herramientas; instrucciones propias delimitadas en el prompt y modelo por defecto opcional. Se eligen en el chat como cualquier agente. Pantalla «Agentes» (`#/agents`) y migración 10 (`user_agents`, SQLite y PostgreSQL).
- Selección de modelo (Fase 3): `GET /api/models` descubre los modelos instalados en Ollama; campo `model` en `/api/chat`, `/api/chat/stream` y `/api/v1/chat` (nombre instalado o `auto`); la conversación recuerda su modelo (migración 9, SQLite y PostgreSQL). Un modelo elegido se usa sin respaldo y, si no está instalado, el error es claro y no se guarda el turno. Selector «Modelo» en el chat que muestra el modelo activo.
- Renombrar conversaciones: `PATCH /api/conversations/{id}` (`{title}`, 1–120 caracteres, solo el propietario, auditoría `conversation.rename` sin el título), botón ✎ en el historial con diálogo propio, y migración 8 (`conversations.title`, SQLite y PostgreSQL).
- Copia automática y verificada de la base SQLite antes de aplicar migraciones pendientes sobre datos existentes (`<nombre>.pre-migration-v<N>-<fecha>.db`); sin copia válida no se migra.
- Auditoría de la Fase 0 (2026-11-22): `AUDIT_REPORT.md`, `IMPLEMENTATION_STATUS.md` (progreso verificado del MVP: 8 de 20) y `ROADMAP.md`. Versión canónica consolidada: `backup/macbook` fusionada con la documentación de `main`.
- Agentes (F27, ADR-0022): `general`, `developer`, `security`, `research`, `productivity`, `data` y `tutor` (el modo tutor pasa a ser un agente). `GET /api/agents`; campo `agent` en `/api/chat`, `/api/chat/stream` y `/api/v1/chat` (`mode` sigue valiendo). Cada agente añade reglas al prompt general y declara sus herramientas: los documentos exigen que el agente tenga la herramienta y que el usuario tenga `documents:read`; el tutor no la tiene. Usos y denegaciones quedan en la auditoría (`agent.tool`, sin contenido). Migración 7: `messages.agent` registra qué agente dio cada respuesta. Selector «Agente» en el chat, que recuerda la elección (también la del antiguo selector de modo) y retoma el agente al reabrir una conversación.
- Docker y Ollama (F26, ADR-0021): servicio `ollama` opcional con el perfil `ollama` (sin puertos, volumen `ollama_models`, healthcheck `ollama list`, endurecido) y el backend esperando a que esté sano solo con el perfil activo. `make up` (preflight de Docker, Compose >= 2.20, modo y red, y `--wait`), `make model` y `make model-check` (`scripts/ollama_model.py`, idempotente, con timeouts y reintentos) y `make smoke` (`scripts/stack.sh`: servicios, salud, modelo, generación real y persistencia tras recrear los contenedores).
- `/api/health` comprueba también que el modelo configurado está instalado (503 «Modelo de IA no disponible»), con la misma llamada a Ollama.
- Modo tutor de programación: `mode: "tutor"` en `/api/chat`, `/api/chat/stream` y `/api/v1/chat`, y un selector «Modo» en el chat. Guía con pistas y no da la solución hasta que hay un intento propio (ADR-0020).
- Evaluación de calidad del modelo: `scripts/quality_eval.py`, 31 casos en `scripts/eval/cases.json` y `make eval` para comparar modelos con el prompt de producción. Puntuación determinista y ejecución del código generado en un contenedor sin red.
- Bloqueo de preguntas sobre el modelo de IA y la infraestructura interna: filtro determinista en el backend (chat, streaming, `/api/v1/chat` y `documents/ask`) que responde con un texto fijo sin consultar al modelo. El prompt de sistema ya no incluye el proveedor, el modelo ni el stack (ADR-0019).
- Documentos PDF con texto: `POST /api/organizations/{id}/documents/pdf` (cuerpo binario) y subida desde Documentos; extracción con `pypdf==7.0.0`, sin OCR, con límites de tamaño, páginas y texto (ADR-0018).
- Documentos en el chat (Fase 4): interruptor «Consultar mis documentos» (opt-in por mensaje) que añade al modelo los mejores fragmentos BM25 de la organización elegida y muestra las fuentes; exige `documents:read` (ADR-0017).
- Gateway (Fase 2): cortacircuitos por proveedor (`AI_BREAKER_THRESHOLD`, `AI_BREAKER_COOLDOWN_SECONDS`) que falla en el acto si Ollama está caído y lo vuelve a probar tras el enfriamiento, `GET /api/admin/models` (salud, modelo configurado, instalado o no, modelos instalados) y pestaña «Modelos» en Administración (ADR-0016).
- Estabilización (Fase 1): `DELETE /api/conversations/{id}` (con botón en el historial), imagen Docker con el frontend incluido, SQLite en modo WAL con espera de bloqueos (ADR-0015), `/api/chat` con el mismo historial acotado y tope de salida que el streaming, y un turno sin respuesta ya no deja mensajes huérfanos.
- Endurecimiento de seguridad (F20): límites de ritmo y concurrencia del modelo, cuerpo máximo, umbral de login por IP configurable, cabeceras adicionales, Swagger cerrable, delimitadores de documentos a prueba de inyección, logs JSON con `request_id`, contenedor con privilegios mínimos e imagen por digest, tests de inyección SQL, Bandit y SBOM en CI, `scripts/prune_backups.sh` y `docs/security/`.
- Rendimiento de inferencia (F19): streaming real Ollama→cliente (`POST /api/chat/stream`, SSE), cliente HTTP único, `keep_alive`/`num_ctx`/`num_thread` configurables, tope de salida adaptativo, historial acotado, métricas de TTFT/carga/tokens por segundo (migración 6, panel de Administración), botón «Detener», Markdown seguro en el chat, `scripts/ollama_benchmark.py`, ADR-0014.
- Estructura de monolito modular: `apps/api`, `packages/{nexaro_core,ai_gateway}`, `products/personal_ai`.
- Auditoría append-only, `/api/admin/audit`, endpoint `/api/health/live`.
- Tests unit/integration/security (96) con cobertura ~94 %; ruff y mypy limpios.
- CI (GitHub Actions), Dockerfile con healthcheck, `.env.example`, ADR-0001..0003.

- AI Gateway (`Gateway`, `GatewayPolicy`, `UsageStore`), proveedores Bedrock y SageMaker, `GET /api/admin/usage`, ADR-0004.

- Migraciones versionadas con checksum (`schema_migrations`), modelo multiorganización, API de organizaciones y miembros, DDL de PostgreSQL con RLS validado con servidor real, ADR-0005.

- Terraform para AWS por entorno (dev/staging/prod), ADR-0006, costes y job de CI con `terraform validate`; sin aplicar.

- Frontend modular (ES Modules, CSS por capas, router por hash, PWA): acceso, registro, chat con historial, administración (usuarios, auditoría, uso) y organizaciones; CSP estricta; prueba E2E con jsdom; ADR-0007.

- Identidad visual y sistema de diseño (F10): tokens claro/oscuro, Inter autoalojada, símbolo y logotipo, iconos PWA, selector de tema, test de contraste WCAG AA, ADR-0008, `docs/design-system.md`.
- Componentes y marco (F11): cabecera con menú de usuario y perfil, tabla de datos (búsqueda, filtros, orden, paginación), estados cargando/error/vacío, avisos, confirmación modal, formularios consistentes y cajón de navegación móvil.
- Prueba en Chromium real (`BROWSER=1 tests/frontend/run.sh`) con capturas de referencia.
- Panel y avisos (F12): `GET /api/dashboard` (actividad del usuario y, solo para administradores, cuentas, uso del modelo y contadores de seguridad) y `GET /api/notifications` (avisos derivados del estado real, sin persistencia ni datos personales); vista `#/dashboard`, gráfico de barras SVG accesible y campana en la cabecera. Sin cifras inventadas: lo que no hay se muestra como 0 o vacío.
- Módulo Developer (F13): claves de API por organización (hash SHA-256, secreto mostrado una vez, caducidad opcional, revocación, auditoría), `POST /api/v1/chat` con `Authorization: Bearer`, uso por clave (`GET /api/organizations/{id}/usage`), migración 3 (SQLite y PostgreSQL), vista `#/developer` y ADR-0009.
- Documentación final (F14): `API.md` completa, sección Frontend en `ARCHITECTURE.md`, guía de instalación y copias en `DEPLOYMENT.md`, pruebas de frontend en `DEVELOPMENT.md`, `SECURITY.md` actualizado e `docs/informe-calidad-profesional.md`.
- Módulo Security (F15): `GET /api/admin/security` y vista `#/security` (solo administradores) con accesos fallidos, denegaciones, bloqueos, IP de origen e incidencias, calculados desde la auditoría existente (sin tablas nuevas); ADR-0010.

### Cambiado
- Seguridad de dependencias: `fastapi` 0.120.4 → 0.160.0 y `starlette` fijado en 1.10.0 (pip-audit encontraba 10 avisos en starlette 0.49.3: PYSEC-2026-161, -248, -249, -2280, -2281).
- Imagen Docker: `apt-get upgrade` de los parches de Debian sobre la base fijada (Trivy marcaba zlib1g, CVE-2026-85091, HIGH con arreglo).
- CI: gitleaks se ejecuta con el binario oficial verificado por checksum sobre todo el historial; `gitleaks-action` fallaba en PR que incluyen el commit raíz.
- CI: `aquasecurity/trivy-action` fijado por commit a v0.36.0; la etiqueta `0.28.0` ya no existe y los jobs `docker` y `terraform-scan` no podían arrancar.
- La app pasa a `create_app()` (factory); el comando de admin es `python -m nexaro_api.bootstrap_admin`.
- Prompt del asistente generado desde proveedor y modelo configurados (sin modelo fijo en código).
- Índice `idx_messages_conversation_id`.

### Corregido
- Tests en Windows: `tests/unit/test_compose_stack.py` y `tests/unit/test_prune_backups.py` ya no llaman a `/bin/bash` (fallaban con `FileNotFoundError: [WinError 2]`). Buscan Bash en este orden: Git Bash en Windows, `shutil.which("bash")` y `/bin/bash` en Unix; sin Bash, los tests que lo necesitan se omiten. Las assertions y los scripts `.sh` no cambian. En Windows 11: 590 aprobados, 3 omitidos y 0 fallidos.
- Conector de Obsidian: `packages/nexaro_core/obsidian/vault.py` tenía `\n` literales en dos líneas (error de sintaxis que impedía importar la app y cargar cualquier test). Se separan las líneas y se aplica `ruff` a `vault.py` y `routers/obsidian.py` (solo formato, sin cambio de comportamiento).
- Instalación desde cero: `/data` se crea en la imagen con propietario 10001. Antes, un volumen nuevo era de root y el backend no podía crear la base. Los volúmenes con datos no cambian (ADR-0021).

### Eliminado
- `backend/` (sustituido por la nueva estructura).

## Fase 1 — `4453ef1`
- Autenticación por cuentas con migración atómica; registro cerrado; sin admins automáticos.
- Developer ampliado (F16): permisos por clave (`chat:write`, `conversations:read`), `GET /api/v1/conversations[/{id}]` limitado a conversaciones creadas con claves de la organización, límite de 60 peticiones/minuto por clave (429 + `Retry-After`), migración 4 (SQLite y PostgreSQL) y ADR-0011.
- Documentos (F17): subida de texto por organización, búsqueda léxica BM25 y preguntas con fuentes (`/api/organizations/{id}/documents`), vista `#/documents`, sin migración nueva y ADR-0012.
- Finanzas, gastos (F18): registro con importes exactos en céntimos, resumen mensual y gráfico de 6 meses, filtros, edición, exportación CSV segura para hojas de cálculo (`/api/organizations/{id}/expenses`), vista `#/finance` solo para propietarios y administradores, migración 5 (SQLite y PostgreSQL con RLS), permisos `expenses:*` y ADR-0013.
