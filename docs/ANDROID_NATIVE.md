# NEXARO Android nativo

## Estado de implementación

Actualizado el 4 de diciembre de 2026. La rama `feat/android-native-client` contiene login, sesión cifrada con Android Keystore, chat SSE, historial, catálogo de modelos y agentes, proyectos personales, y un primer explorador de archivos con subida y descarga mediante el selector seguro de documentos Android. Los cambios de archivos aún deben pasar CI. La conexión con FastAPI real y las pruebas en teléfono físico siguen pendientes.

## Decisión

El cliente Android será una aplicación nativa desarrollada con Kotlin y Jetpack Compose. No se utilizará PWA, WebView ni Capacitor como base de la aplicación.

El cliente móvil consume la API FastAPI existente. Ollama, SQLite, los agentes y las herramientas de ejecución permanecen en el ThinkPad/servidor privado. La aplicación Android no incorpora un runtime de modelos ni ejecuta comandos locales en nombre de los agentes.

La aplicación web de escritorio (HTML, CSS y ES Modules) se mantiene sin migración a React/Next.js y sin cambios de arquitectura.

## Arquitectura

```
NEXARO Android (Kotlin + Jetpack Compose)
  ├── UI: Compose, Navigation, Material 3
  ├── Domain: casos de uso y modelos de dominio
  ├── Data: repositorios y DTOs
  ├── Network: cliente HTTPS, cookies, REST y SSE
  ├── Security: Android Keystore y desbloqueo biométrico local
  └── Storage: preferencias no sensibles y caché efímera
                  │
                  │ HTTPS dentro de la tailnet
                  ▼
        Tailscale Serve :443 (ThinkPad)
                  │ proxy a 127.0.0.1
                  ▼
             FastAPI /api
                  │ red Docker interna
                  ▼
              Ollama + SQLite
```

## Integración con la API existente

Rutas verificadas en `main` durante el diseño:

| Función | API |
|---|---|
| Inicio de sesión | `POST /api/auth/login` |
| Sesión actual | `GET /api/auth/me` |
| Cierre de sesión | `POST /api/auth/logout` |
| Modelos disponibles | `GET /api/models` |
| Agentes disponibles | `GET /api/agents` |
| Chat no streaming | `POST /api/chat` |
| Chat en streaming | `POST /api/chat/stream` |
| Proyectos | `GET/POST /api/projects` y `GET /api/projects/{id}` |
| Archivos | `GET/POST /api/files` y rutas de contenido |
| Agentes personales | `/api/agents/custom` |

La lista anterior es un inventario inicial, no una afirmación de que todas las pantallas móviles estén implementadas. Antes de conectar cada función se comprobarán los esquemas de petición/respuesta y los permisos de la ruta.

### Sesión y protección CSRF

- El backend actual autentica mediante cookie de sesión HttpOnly, Secure cuando se usa HTTPS y SameSite=Strict.
- El cliente nativo mantendrá la cookie en un almacén de cookies en memoria durante la sesión. No guardará contraseñas ni tokens en preferencias.
- Para persistencia entre reinicios, se evaluará una credencial revocable y de alcance limitado; no se copiará el token de sesión a almacenamiento plano.
- Las peticiones de escritura deben cumplir la validación Origin del backend. El cliente enviará el Origin HTTPS exacto del servidor configurado, y las pruebas verificarán que coincide con `ALLOWED_ORIGINS`.
- El acceso remoto utilizará exclusivamente la URL HTTPS privada de Tailscale. No se permitirá HTTP en producción, Tailscale Funnel, puertos de router ni exposición de FastAPI/Ollama en `0.0.0.0`.
- La biometría será un bloqueo local para abrir la app o revelar contenido. No sustituye la autenticación del servidor.

### Streaming

La API web actual utiliza Server-Sent Events (SSE) para `POST /api/chat/stream`. La app nativa debe consumir el mismo flujo con lectura incremental y cancelación. No se añadirá WebSocket hasta que exista una necesidad de backend que lo justifique.

## Módulos móviles

1. **NEXARO Chat**: conversaciones, historial, selector de modelos, agentes y respuestas en streaming.
2. **NEXARO Agents**: catálogo de agentes, detalle, creación de tareas y seguimiento de estados que exponga el backend.
3. **NEXARO IDE**: acceso a proyectos/workspaces, lectura de archivos, diffs y revisión de cambios. Las operaciones de escritura y aprobación deben pasar por los mecanismos del backend y requerir confirmación explícita.
4. **NEXARO Projects**: listado y detalle de proyectos, conversaciones asociadas y archivos.

La app no tendrá una terminal remota ni ejecutará shell directamente. No se expondrán Docker ni el socket Docker al móvil.

## Estructura propuesta

```
android/
  settings.gradle.kts
  build.gradle.kts
  gradle/
  app/
    build.gradle.kts
    src/main/
      AndroidManifest.xml
      java/com/nexaro/mobile/
        MainActivity.kt
        NEXAROApp.kt
        core/
          network/
          security/
          model/
          ui/
        feature/
          auth/
          chat/
          agents/
          ide/
          projects/
    src/test/
    src/androidTest/
```

La estructura se creará de forma incremental. Las versiones de Gradle, Android Gradle Plugin, Kotlin y Compose se fijarán juntas y se validarán en CI; no se introducirán versiones supuestas sin comprobar compatibilidad.

## Fases de entrega

### A. Base Android y primera pantalla
- Proyecto Android nativo Kotlin/Compose. **Implementado parcialmente.**
- Configuración Gradle y manifiesto con tráfico HTTP en claro desactivado.
- Pantalla de configuración HTTPS e inicio de sesión.
- Cliente OkHttp y CookieJar de sesión en memoria.
- Tests de CookieJar, política HTTPS y parser SSE.
- Gradle Wrapper pendiente.
- Resultado de compilación y tests pendiente de validación en Android CI.
- Sin credenciales ni datos de ejemplo dentro del repositorio.

### B. Autenticación
- Configuración de URL HTTPS y rechazo de HTTP, credenciales embebidas, rutas y parámetros. La URL del servidor se conserva en preferencias no sensibles. **Implementado.**
- Login y logout contra `/api/auth/login` y `/api/auth/logout`. **Implementado.**
- Cookie jar en memoria; la cookie no se guarda en disco. **Implementado.**
- Cabecera Origin derivada de la URL configurada. **Implementado; falta validar contra servidor real.**
- Redirecciones HTTP desactivadas y borrado de la sesión cuando el servidor devuelve 401. **Implementado.**
- Restauración de sesión al reabrir la app y biometría opcional. Pendiente.

### C. Chat
- Envío al endpoint `POST /api/chat/stream` con agente general. **Implementado.**
- SSE incremental usando el formato actual del backend (`data: {"event":"token","content":"..."}`). **Implementado.**
- Cancelación al cerrar la pantalla o cancelar el colector. **Implementado en el cliente de red.**
- Historial de conversaciones, detalle y reapertura de mensajes. **Implementado.**
- Catálogo/selector de modelos y agentes. **Implementado.**
- Reconexión, restauración de streaming interrumpido y gestión de reintentos. Pendiente.

### D. Proyectos y archivos
- Listado, creación y detalle de proyectos personales, con sus conversaciones asociadas.
- Abrir una conversación existente y crear una nueva desde un proyecto; el primer mensaje usa `project_id` y el backend aplica instrucciones y preferencias del proyecto. **Implementado en la rama; CI pendiente para estos cambios.**
- Listado de archivos propios, con filtro por proyecto, y descarga a una ubicación elegida con el selector de documentos Android. **Implementado en la rama; CI pendiente.**
- Subida mediante el selector de documentos Android, con tope local de 10 MB y validación final de tipo, contenido y cuota por FastAPI. Permite asociar el archivo al proyecto abierto. **Implementado en la rama; CI pendiente.**
- Renombrar, mover y eliminar archivos pendientes.
- Estados vacíos, errores de permisos y progreso de carga para archivos. Pendiente.

### E. IDE y agentes
- Integración con los endpoints que estén disponibles y auditados.
- Diffs legibles y confirmación humana antes de aplicar cambios.
- No ejecutar herramientas desde el dispositivo.
- No activar agentes autónomos hasta validar Agent Runtime, Workspace Broker y sandbox.

### F. Distribución
- APK debug para pruebas en dispositivo.
- APK release y AAB firmados con claves fuera del repositorio.
- CI para lint, unit tests, instrumented tests y build.
- Política de versiones y notas de versión.

## Criterios de seguridad y aceptación

- No se almacenan contraseñas, cookies o tokens en texto plano.
- Solo HTTPS para servidores remotos; certificados no se omiten ni se aceptan certificados arbitrarios.
- El host debe ser una URL HTTPS privada autorizada por el usuario.
- No hay permisos Android de almacenamiento amplio, contactos, ubicación o micrófono sin una función que los necesite.
- La app no incorpora claves de proveedor ni credenciales de Tailscale.
- Las peticiones respetan autenticación, Origin, autorización y límites del backend.
- Las pruebas cubren sesión expirada, red caída, SSE interrumpido, respuestas 401/403/429 y servidor no disponible.
- Las operaciones del IDE requieren confirmación explícita y muestran el diff antes de aplicar.
- Las pruebas reales en Android y Tailscale se marcan pendientes hasta ejecutarse en los dispositivos.

## Fuera de alcance de esta primera rama

- iOS.
- PWA, service worker y Capacitor.
- Reescritura del frontend de escritorio.
- Migración del backend o de Ollama al teléfono.
- Acceso público a Internet, Funnel o apertura de puertos del router.
- Ejecución de shell, Docker o herramientas de agentes directamente desde Android.


## Contratos de API ya conectados

- `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`.
- `POST /api/chat/stream` (SSE).
- `GET /api/conversations`, `GET /api/conversations/{id}`.
- `GET /api/models`, `GET /api/agents`.
- `GET /api/projects`, `POST /api/projects`, `GET /api/projects/{id}`.
- `GET /api/files` (opcionalmente filtrado por `project_id`), `POST /api/files?name=...` (con `project_id` opcional), `GET /api/files/{id}/content`.

Los permisos y la propiedad de las conversaciones se siguen comprobando en FastAPI. La app móvil no utiliza IDs de usuario enviados por el cliente para obtener conversaciones.
