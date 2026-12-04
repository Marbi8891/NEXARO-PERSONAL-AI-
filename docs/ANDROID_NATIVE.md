# NEXARO Android nativo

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
| Proyectos | `GET/POST /api/projects` y rutas de detalle |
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

### A. Base compilable
- Proyecto Android nativo Kotlin/Compose.
- Configuración Gradle reproducible.
- Tema, navegación y pantalla de configuración de servidor.
- Tests de arranque, navegación y validación de URL.
- Sin credenciales ni datos de ejemplo dentro del repositorio.

### B. Autenticación
- Configuración de URL HTTPS.
- Login, comprobación de sesión y logout.
- Cookie jar seguro en memoria y Origin correcto.
- Errores de sesión expirada y reconexión.
- BiometricPrompt como bloqueo local opcional.

### C. Chat
- Modelos y agentes disponibles desde API.
- Historial y selección de conversación cuando el contrato esté verificado.
- SSE incremental, cancelación, timeout y reconexión controlada.
- No duplicar mensajes cuando se reintenta una petición.

### D. Proyectos y archivos
- Listado y detalle de proyectos.
- Archivos propios, subida y descarga con límites del backend.
- Estados vacíos, errores de permisos y progreso de carga.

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
