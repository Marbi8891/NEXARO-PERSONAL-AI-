# ADR-IDE-001 — Autenticación de NEXARO IDE con NEXARO AI Core

- **Estado:** En revisión; ampliación de permisos de workspace y Patch Engine en PR #92.
- **Fecha:** 2026-12-02.
- **Ámbito:** Aplicación Electron local y API FastAPI.

## Contexto

NEXARO IDE consulta actualmente `GET /api/health/live` sin credenciales. Para habilitar chat y streaming necesita una identidad revocable que no dependa de la sesión web.

El backend actual usa sesiones opacas de 256 bits en cookies `HttpOnly; SameSite=Strict`, valida `Origin` en operaciones web y consulta la base de datos en cada petición (ADR-0003). La API pública usa claves Bearer `nxr_` asociadas a una organización y a scopes `chat:write` y `conversations:read`. Las claves se muestran una sola vez, se almacenan como SHA-256 y se revocan por organización. No son credenciales específicas de un dispositivo.

## Decisión propuesta

Añadir un mecanismo de emparejamiento de dispositivo aprobado desde una sesión web ya autenticada. Cada instalación de NEXARO IDE tendrá una credencial propia, con identidad y revocación independientes. El backend genera un token opaco de un solo uso y el IDE abre automáticamente la página de aprobación en el navegador. El usuario confirma el nombre del equipo y pulsa «Aprobar dispositivo»; no introduce códigos.

No se reutilizarán:
- La cookie de sesión web ni su almacén del navegador.
- Una clave de API personal o de organización.
- Contraseñas del usuario.
- Tokens incluidos en archivos de configuración, variables de entorno, logs o argumentos de proceso.

### Flujo de emparejamiento

1. El usuario abre «Conectar cuenta» en NEXARO IDE. Electron Main solicita al Core local iniciar un emparejamiento.
2. El Core crea una solicitud pendiente con identificador aleatorio, token de aprobación de un solo uso y secreto de verificación del dispositivo. Solo almacena hashes de ambos secretos.
3. Electron abre automáticamente el navegador mediante una ruta local que contiene el token en el fragmento URL. La aplicación elimina el token de la barra de direcciones al cargar la vista.
4. Si hace falta, el usuario inicia sesión. La página muestra el nombre del dispositivo y la cuenta activa; requiere una acción explícita de aprobación. No se introduce ningún código.
5. El backend valida sesión, CSRF/Origin, caducidad, intentos y estado. Registra la aprobación y la identidad del usuario. La solicitud queda vinculada al usuario aprobador.
6. Electron Main consulta el estado usando el identificador y el secreto de verificación. Solo tras la aprobación recibe una credencial opaca de dispositivo, una sola vez.
7. Electron guarda la credencial mediante `safeStorage` de Electron (Windows DPAPI en Windows). Si el almacén seguro no está disponible o no está cifrado, no se permite persistirla; la interfaz explica cómo resolverlo.
8. El IDE usa la credencial únicamente desde Electron Main. El renderer no recibe el secreto. Logout elimina la credencial local y la revocación desde web invalida la credencial en servidor.

El token de aprobación debe tener al menos 256 bits de entropía, almacenarse como hash, limitar intentos por IP y por solicitud, invalidarse tras aprobación/caducidad y no aparecer en logs. El secreto de verificación debe ser independiente del token de aprobación.

### Credencial y autorización

- Token opaco aleatorio de al menos 256 bits; en servidor se guarda solo SHA-256.
- Una credencial por instalación/dispositivo, con identificador no secreto, nombre, propietario, fechas de creación/último uso, expiración y revocación.
- Duración inicial propuesta: 30 días, sin renovación silenciosa en la primera versión. Al caducar, repetir emparejamiento.
- Scopes: `chat:write`, `conversations:read`, `workspaces:read`, `workspaces:write`, `patches:propose`, `patches:apply` y `factory:instantiate`. Se comprueban en cada petición; los dispositivos ya vinculados deben volver a emparejarse para recibir los nuevos scopes.
- La identidad de dispositivo puede usar el chat y leer sus conversaciones, crear y leer workspaces propios, instanciar plantillas de Project Factory y proponer PatchSets. La aprobación y aplicación de un PatchSet se solicita desde una acción IPC concreta; Electron Main muestra un diálogo nativo con resumen, archivos, diff y hash antes de llamar a la API de aprobación y aplicación. El token no llega al renderer ni al modelo.
- No concede acceso a administración, API keys, organizaciones, archivos privados, terminal ni ejecución de herramientas.
- La autorización del usuario se comprueba en cada petición; una cuenta desactivada, pendiente o eliminada no puede seguir usando el dispositivo.
- La conversación y el contexto se limitan al usuario autenticado. Para generar un PatchSet, el backend envía al modelo el prompt y solo los archivos seleccionados por el usuario. El modo predeterminado es local; si `AI_ALLOW_CLOUD=true`, además se exige marcar una casilla y confirmar un diálogo nativo antes de enviar el código a un proveedor cloud.
- Las credenciales se envían en `Authorization: Bearer`; nunca en query string ni URL.

### Transporte y límites

- En esta fase solo se permite Core en `http://127.0.0.1`; rechazar LAN, DNS, dominios externos y redirecciones.
- El token solo se transmite por loopback al proceso Core local. Si se plantea Core remoto en el futuro, exigir HTTPS y una revisión de amenazas independiente.
- Electron Main valida la URL, el timeout y la estructura JSON de las respuestas. El renderer accede a operaciones IPC concretas, no a `fetch`, Node ni al token.
- No habilitar CORS general para el IDE. El inicio/consumo de pairing solo acepta peticiones sin Origin y con `X-NEXARO-Desktop: 1`; cualquier Origin en esas rutas se rechaza. Chat Bearer puede llegar sin Origin solo con un token `nxr_d_`; si incluye Origin, debe estar en la allowlist. La aprobación web, la revocación y el chat con cookie de sesión mantienen la validación Origin.
- Aplicar rate limits al inicio, consulta y aprobación del emparejamiento, así como a chat y streaming. Respuestas de error no deben revelar si un token de aprobación o credencial existe.
- Registrar eventos de creación, aprobación, rechazo, expiración, uso relevante y revocación sin registrar secretos, mensajes ni contenido del workspace.

## Alternativas descartadas

1. **Reutilizar la cookie web:** acopla Electron al navegador, amplía el riesgo CSRF y complica logout/revocación. No se acepta.
2. **Guardar una API key `nxr_` en configuración:** las claves actuales pertenecen a una organización, requieren permisos de gestión y no identifican una instalación. Su ciclo de vida y scopes no están diseñados para dispositivos personales. No se acepta como solución por defecto.
3. **Contraseña en el IDE:** crea un segundo flujo de login, aumenta la exposición de credenciales y exige replicar controles de fuerza bruta. No se acepta.
4. **Token fijo en `.env` o código:** no es revocable por dispositivo y puede filtrarse por repositorios, logs o copias. No se acepta.

## Implementación actual

El trabajo está dividido en PRs apiladas y sigue en revisión:

- PR #72: migraciones, servicio de emparejamiento, credenciales hash, expiración, revocación, auditoría y rate limits.
- PR #77: enlace opaco de aprobación generado por el backend, apertura automática del navegador, confirmación web sin introducir códigos y consulta automática desde el IDE.
- PR #73: interfaz web para aprobar, listar y revocar dispositivos.
- PR #74: flujo Electron Main, almacenamiento cifrado con `safeStorage` y DPAPI en Windows. El renderer no recibe el token ni el verificador.
- PR #75: autenticación Bearer con scopes para chat y lectura de conversaciones; aislamiento por propietario y límites de acceso para dispositivos.
- PR #76: interfaz de chat en el IDE, historial y streaming SSE a través de Electron Main. El token nunca llega al renderer.
- PR #92: acceso de dispositivo a workspaces, Project Factory y Patch Engine; generación de PatchSets desde el backend, revisión de diff y aprobación nativa antes de aplicar. El runner y la ejecución de agentes siguen deshabilitados hasta verificar el Docker Broker.

El IDE usa el agente Tutor. No habilita herramientas de agente, archivos, proyectos, terminal ni operaciones de escritura sobre conversaciones.

## Criterios de aceptación

- Una instalación no puede autenticarse hasta que el usuario apruebe explícitamente el emparejamiento en la web.
- La aprobación usa un token aleatorio de un solo uso; no requiere introducir códigos manualmente y el token solo se almacena como hash en la base de datos.
- Un token de aprobación no puede reutilizarse ni aceptarse después de caducar.
- La credencial no se almacena en claro en disco, renderer, logs ni base de datos.
- Revocar un dispositivo invalida su siguiente petición.
- Una cuenta suspendida o sin aprobación pierde acceso.
- Una credencial no puede leer conversaciones ni workspaces de otro usuario ni acceder a endpoints administrativos.
- El renderer no puede aplicar cambios directamente: la aprobación requiere el diálogo nativo de Electron Main y el backend vuelve a comprobar el hash.
- No se puede invocar terminal, Git de escritura ni herramientas de agente mediante esta identidad.
- Las pruebas cubren ataques de replay, fuerza bruta, IDOR y revocación.
- La conexión y el chat siguen funcionando sin modificar la autenticación web existente.

## Fuera de alcance

- Core remoto o multi-host.
- Renovación automática de credenciales.
- Sincronización de archivos del workspace con carpetas del host.
- Ejecución de código y agentes autónomos hasta verificar el sandbox.
- Ejecución de herramientas de agente, terminal, comandos y operaciones Git de escritura.
- Distribución/firmado del instalador de Windows.

## Referencias internas

- ADR-0003 — Autenticación por sesiones con cookie.
- ADR-0009 — Claves de API por organización.
- ADR-0011 — Scopes de claves y API de lectura.
- `apps/api/nexaro_api/deps.py` — `CurrentUser`, `ChatUser`, `ConversationUser` y scopes de dispositivo.
- `packages/nexaro_core/api_keys/service.py` — generación, hash, expiración y revocación de claves.
- `docs/security/THREAT_MODEL.md` — fronteras de confianza y controles actuales.
