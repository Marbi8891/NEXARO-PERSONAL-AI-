# NEXARO en Android: PWA y acceso privado

## Estado actual

La aplicación ya incluye la base PWA en `frontend/`:

- `manifest.webmanifest`: nombre, iconos, colores y modo `standalone`.
- `sw.js`: caché del armazón estático.
- `js/main.js`: registra el service worker únicamente en un contexto seguro (HTTPS o localhost).
- La interfaz usa HTML, CSS y ES Modules; no requiere React, Vite ni un servidor frontend separado.
- La API y el frontend se sirven desde la misma aplicación FastAPI. Las llamadas usan rutas relativas y cookies same-origin.

Por tanto, la primera fase no requiere reescribir la interfaz ni añadir otro servidor web.

## Arquitectura elegida

```
Android (Chrome, PWA)
       │
       │ Tailscale / WireGuard dentro de tu red privada
       ▼
ThinkPad (Windows + Docker Desktop)
       │
       ├── Tailscale Serve :443 (HTTPS)
       │        └── proxy a 127.0.0.1:<puerto>
       │
       └── nexaro-backend (FastAPI)
                └── red Docker interna → Ollama
```

La misma URL privada sirve cuando el móvil está en casa y cuando está fuera. Tailscale crea una conexión privada entre tus dispositivos; no es necesario abrir puertos del router ni publicar el backend en la LAN. El backend debe seguir enlazado a `127.0.0.1`, Ollama no debe publicar puertos y SQLite permanece dentro del volumen Docker.

**No se debe activar Tailscale Funnel**, abrir puertos del router ni publicar FastAPI/Ollama en `0.0.0.0`.

Si en el futuro se exige acceso directo por Wi-Fi sin Tailscale, será un modo LAN distinto: necesitará un proxy HTTPS local, certificados de confianza en Android y una revisión adicional de firewall y CSRF. No se habilita cambiando simplemente el bind del backend.

## Fase 1: instalar la PWA

### Preparación en el ThinkPad

1. Arranca Docker Desktop, el contenedor `nexaro-backend` y Ollama.
2. Comprueba que NEXARO funciona localmente e inicia sesión.
3. Instala Tailscale para Windows e inicia sesión con la cuenta que usarás en Android.
4. Instala Tailscale en Android con esa misma cuenta.
5. En la consola de Tailscale activa MagicDNS y HTTPS Certificates.
6. Ejecuta el diagnóstico, sin cambios de configuración:

   ```powershell
   pwsh -File .\scripts\remote_access.ps1 check
   ```

7. Consulta el plan con el puerto detectado desde Docker:

   ```powershell
   pwsh -File .\scripts\remote_access.ps1 plan
   ```

8. Revisa la salida. Comprueba que el backend está publicado solo en loopback, que Ollama no publica puertos y que no hay Funnel activo.

### Activación remota

Cuando hayas revisado el diagnóstico y quieras activar el acceso privado, ejecuta tú:

```powershell
pwsh -File .\scripts\remote_access.ps1 enable -Apply
```

El script debe detectar el puerto del contenedor FastAPI y negarse a continuar si el backend está expuesto en todas las interfaces o si Ollama publica puertos.

Añade la URL HTTPS real de Tailscale a `ALLOWED_ORIGINS` en el archivo `.env` y establece:

```dotenv
COOKIE_SECURE=true
ALLOWED_ORIGINS=https://<thinkpad>.<tailnet>.ts.net,http://127.0.0.1:<puerto>,http://localhost:<puerto>
```

Conserva los orígenes locales que ya utilices. No copies literalmente los marcadores entre ángulos. Recrea solo el backend, sin borrar volúmenes:

```powershell
docker compose up -d --no-deps backend
```

Vuelve a ejecutar `check`. Si el despliegue usa una carpeta distinta, ejecuta los comandos desde esa carpeta o proporciona la ruta completa al script y al archivo Compose.

### Instalar en Android

1. Activa Tailscale en el móvil.
2. Abre Chrome y entra en la URL HTTPS de Tailscale del ThinkPad.
3. Inicia sesión en NEXARO.
4. Abre el menú de Chrome y selecciona **Instalar aplicación** o **Añadir a pantalla de inicio**.
5. Abre NEXARO desde el icono instalado.

La PWA utiliza la API del ThinkPad. El ThinkPad, Docker Desktop y Ollama deben estar encendidos para conversar o ejecutar agentes. La caché offline conserva recursos estáticos; no guarda conversaciones ni permite inferencias sin conexión. El service worker excluye las rutas `/api/` para no almacenar respuestas autenticadas.

## Fase 2: validación móvil

Antes de preparar una APK, comprobar:

- Instalación desde Chrome en Android y apertura en modo standalone.
- Login, logout, expiración de sesión y cambio de contraseña.
- Chat normal y streaming SSE con respuestas largas.
- Selector de modelos y agentes.
- Carga y descarga de archivos desde Android.
- Navegación móvil, teclado virtual, rotación y pantallas estrechas.
- Reconexión al cambiar entre Wi-Fi y datos móviles.
- Que ninguna respuesta de `/api/` se almacena en Cache Storage.
- Que cerrar sesión no deja datos privados disponibles en la caché.
- Que Tailscale Serve no expone Funnel ni puertos públicos.

Los tests actuales de frontend y backend deben seguir pasando. Las pruebas reales de Android y de la red privada requieren ejecutarse en los dispositivos y el ThinkPad; no se consideran superadas por compilar o por pasar CI.

## Fase 3: APK Android

Solo después de validar la PWA:

1. Añadir Capacitor como capa Android, manteniendo el frontend HTML/CSS/ES Modules y la API FastAPI.
2. Crear el proyecto Android en una carpeta dedicada, por ejemplo `android/`.
3. Configurar identificador de aplicación, icono, splash screen y orientación.
4. Mantener el backend remoto como servicio; la APK no incluirá Ollama ni SQLite.
5. Aplicar almacenamiento seguro de credenciales si se introduce autenticación nativa. No guardar tokens de sesión en localStorage.
6. Generar APK de depuración y probar en el Android real.
7. Firmar una versión release y guardar las claves fuera del repositorio.

Capacitor no sustituye FastAPI ni convierte el modelo local en un modelo que se ejecuta en el teléfono. El ThinkPad seguirá haciendo el trabajo de IA.

## Criterios de aceptación

- [ ] PWA instalable en Android desde HTTPS.
- [ ] Misma URL privada funciona en casa y fuera de casa con Tailscale.
- [ ] Backend enlazado solo a loopback.
- [ ] Ollama sin puertos publicados.
- [ ] Cookies Secure y validación de Origin configuradas para el dominio privado.
- [ ] No se cachean rutas autenticadas ni respuestas de API.
- [ ] Chat, agentes, modelos y subida de archivos validados en Android.
- [ ] Pruebas de desconexión y recuperación superadas.
- [ ] APK generada y probada después de cerrar la fase PWA.

## Retirada del acceso remoto

Para retirar la publicación HTTPS:

```powershell
pwsh -File .\scripts\remote_access.ps1 disable -Apply
```

Desconecta o elimina el dispositivo desde la consola de Tailscale si ya no debe tener acceso. No hace falta borrar datos de NEXARO.
