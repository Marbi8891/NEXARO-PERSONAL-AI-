# NEXARO Android

Cliente Android nativo en Kotlin y Jetpack Compose. El diseño y el contrato de integración están en [docs/ANDROID_NATIVE.md](../docs/ANDROID_NATIVE.md).

## Requisitos

- JDK 17.
- Gradle 9.6.0.
- Android SDK Platform 37.2.
- Android SDK Build Tools 36.0.0.
- Android Studio compatible con Android Gradle Plugin 9.4.0.

## Estado de implementación

La rama contiene una primera versión funcional del cliente:

- Configuración y almacenamiento del servidor HTTPS.
- Login, comprobación y restauración de sesión.
- Cookie de sesión HttpOnly cifrada con AES-GCM mediante Android Keystore. Solo se persiste si es Secure, HttpOnly y pertenece exactamente al host HTTPS configurado.
- Logout y borrado local de credenciales; una respuesta 401 invalida la sesión.
- Chat con SSE incremental.
- Historial de conversaciones, detalle y apertura de mensajes anteriores.
- Catálogo y selector de modelos instalados.
- Catálogo y selector de agentes integrados y personales.
- Tests JVM de política HTTPS, parser SSE y CookieJar en memoria.

La compilación y los tests automatizados están pendientes de confirmación en Android CI. No se ha probado aún con una instancia FastAPI real ni en un teléfono físico. Tampoco se ha generado una APK firmada de release.

## Compilación local

El repositorio todavía no incluye Gradle Wrapper. En un entorno con Gradle 9.6.0 instalado, desde esta carpeta:

```bash
gradle :app:testDebugUnitTest :app:assembleDebug
```

En Windows:

```powershell
gradle :app:testDebugUnitTest :app:assembleDebug
```

La CI de GitHub instala Gradle 9.6.0 y el SDK necesario para compilar y ejecutar los tests. Si el job termina correctamente, publica el APK debug como artefacto temporal de GitHub Actions.

No añadas claves de firma, contraseñas ni credenciales de Tailscale al repositorio.
