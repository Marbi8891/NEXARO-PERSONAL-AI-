# NEXARO Android

Cliente Android nativo en Kotlin y Jetpack Compose. El diseño y el contrato de integración están en [docs/ANDROID_NATIVE.md](../docs/ANDROID_NATIVE.md).

## Requisitos

- JDK 17.
- Gradle 9.6.0.
- Android SDK Platform 37.2.
- Android SDK Build Tools 36.0.0.
- Android Studio compatible con Android Gradle Plugin 9.4.0.

## Estado de implementación

La primera pantalla funcional ya permite configurar el servidor HTTPS, iniciar sesión y conversar con el backend FastAPI mediante SSE.

- Login y comprobación de credenciales devueltas por el backend.
- Cookie de sesión HttpOnly gestionada por un CookieJar en memoria.
- Logout con limpieza local de la cookie.
- Bloqueo de URL HTTP, credenciales en URL, rutas y parámetros.
- Redirecciones HTTP desactivadas en OkHttp.
- Chat con recepción incremental de fragmentos `token.content`.
- Tests JVM para cookies, validación de servidor y parser SSE.

Todavía no están implementados el historial de conversaciones, modelos, selector de agentes, proyectos, IDE, biometría ni persistencia de configuración. No se ha generado aún una APK firmada ni se han realizado pruebas en un teléfono real.

## Compilación local

El repositorio todavía no incluye Gradle Wrapper. En un entorno con Gradle 9.6.0 instalado, desde esta carpeta:

```bash
gradle :app:testDebugUnitTest :app:assembleDebug
```

Para generar el wrapper localmente:

```bash
gradle wrapper --gradle-version 9.6.0
```

En Windows:

```powershell
gradle :app:testDebugUnitTest :app:assembleDebug
```

La CI de GitHub instala Gradle 9.6.0 y el SDK necesario para compilar y ejecutar los tests.

No añadas claves de firma, contraseñas ni credenciales de Tailscale al repositorio.
