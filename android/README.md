# NEXARO Android

Cliente Android nativo en Kotlin y Jetpack Compose. El diseño y el contrato de integración están en [docs/ANDROID_NATIVE.md](../docs/ANDROID_NATIVE.md).

## Requisitos de compilación

- Android Studio compatible con Android Gradle Plugin 9.4.0.
- JDK 17.
- Android SDK Platform 37.
- Gradle 9.6.0.

## Estado

La rama contiene el esqueleto nativo inicial y una pantalla Compose de arranque. La autenticación, el cliente HTTP, SSE y las funciones de producto todavía no están implementados.

El repositorio aún no incluye Gradle Wrapper. En un entorno con Gradle 9.6.0 instalado, desde esta carpeta ejecuta:

```bash
gradle wrapper --gradle-version 9.6.0
./gradlew :app:assembleDebug
```

En Windows:

```powershell
gradle wrapper --gradle-version 9.6.0
.\gradlew.bat :app:assembleDebug
```

No añadas claves de firma, contraseñas ni credenciales de Tailscale al repositorio.
