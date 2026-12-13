# Acceso remoto privado: NEXARO Private Network (Tailscale)

Objetivo: usar NEXARO desde el Android, el ThinkPad y el MacBook **sin** abrir puertos del router,
sin publicar el backend en Internet y sin exponer Ollama ni SQLite. Decisión: [ADR-0053](docs/decisions/0053-private-network.md).

**Estado: preparado, NO activado.** Instalar Tailscale, iniciar sesión, programar el agente y
publicar con Serve cambian el sistema y la red. Los pasos marcados «(tú)» requieren tu
autorización y los haces tú.

Todos los comandos son de **PowerShell 7** (`pwsh`; el prompt empieza por `PS`). Se ejecutan desde
la carpeta del repositorio. En el ThinkPad, el 7 de diciembre de 2026, es `C:\Users\pc\NEXARO-main`.

## Arquitectura

```
Android / MacBook ──(WireGuard, solo dispositivos de tu tailnet)──► ThinkPad (Windows)
                                                                   tailscale serve :443 (HTTPS)
                                                                        │ proxy local
                                                                        ▼
                                                     127.0.0.1:<puerto> → contenedor nexaro-backend
                                                                        │ red Docker interna
                                                                        ▼
                                                              Ollama y SQLite (sin puertos)

Agente (tarea programada, cada minuto) ── status.json ──► carpeta montada en solo lectura
                                                           ▼
                                             Control Center → Red privada (solo lectura)
```

- **Serve, nunca Funnel.** La URL `https://<equipo>.<tailnet>.ts.net` solo resuelve y responde
  dentro de tu tailnet, con un certificado válido emitido por Tailscale. Funnel publicaría NEXARO
  en Internet: el script nunca lo usa, se niega a activar Serve si lo detecta y el panel abre una
  alerta crítica.
- **El backend solo escucha en `127.0.0.1:<puerto>`.** Serve hace de proxy local, así que no hace
  falta `0.0.0.0` ni reglas de entrada en el firewall.
- **Ollama y SQLite** no publican puertos. El agente y el panel lo comprueban.
- **Autenticación.** La de NEXARO sigue igual: sesión, Origin, límites y rol de administrador para
  el Control Center. Tailscale añade una capa (solo tus dispositivos llegan a la URL), pero no la
  sustituye.
- **Panel.** El Control Center no puede cambiar Tailscale: el backend corre en un contenedor
  Linux y Tailscale vive en Windows. Un **agente de lectura** escribe el estado real y el panel lo
  muestra. Activar o retirar Serve lo haces tú con el script; el panel te da los comandos exactos.

Alternativas descartadas:
- abrir el puerto en el router (exposición pública);
- `0.0.0.0` en la LAN (sin TLS: cualquiera de la wifi llega al login);
- túneles públicos como Cloudflare Tunnel o ngrok;
- Tailscale en un contenedor, o un agente con acciones (ADR-0053).

## Puerto de NEXARO (8001 u 8002)

El puerto por defecto del repositorio es **8001**. En el ThinkPad, NEXARO está en **8002**, porque
el 8001 lo usa otro servicio (`nexaro-prompt-library`).

El script ya no supone 8001. Lo detecta en este orden:
1. el puerto que publica el contenedor `nexaro-backend`;
2. `NEXARO_PORT` en `.env`;
3. 8001.

`enable` se niega a publicar si no puede confirmar en Docker que el puerto es de `nexaro-backend`
y que responde. Así se evita publicar en la tailnet otro servicio por error.

## Instalación y activación en Windows

1. **(tú)** Instala Tailscale para Windows (https://tailscale.com/download/windows) e inicia
   sesión. Instala Tailscale en Android (Google Play) y, si quieres, en el MacBook, **con la misma
   cuenta**.
2. **(tú)** En https://login.tailscale.com/admin/dns, activa **MagicDNS** y **HTTPS
   Certificates**.
3. Comprueba el estado (solo lectura):

   ```powershell
   pwsh -File .\scripts\remote_access.ps1 check
   ```

4. **(tú)** Programa el agente que alimenta el panel. Sin `-Apply` solo muestra lo que haría:

   ```powershell
   pwsh -File .\scripts\remote_access.ps1 install-task -Apply
   ```

   Crea la tarea «NEXARO Network Snapshot»:
   - se ejecuta cada minuto, con tu usuario, sin ventana y aunque no hayas iniciado sesión (S4U);
   - escribe `%USERPROFILE%\NEXARO-Network\status.json`.

   El backend lee esa carpeta en `/network`, en solo lectura. Si la quieres en otro sitio, pon
   `NEXARO_NETWORK_ROOT` en `.env` y usa también `-OutDir`.
5. **(tú)** Publica NEXARO solo en la tailnet:

   ```powershell
   pwsh -File .\scripts\remote_access.ps1 enable -Apply
   ```

   Equivale a `tailscale serve --bg --https=443 http://127.0.0.1:<puerto detectado>`.
6. **(tú)** En `.env` (no se versiona), con tu URL real y tu puerto:

   ```
   ALLOWED_ORIGINS=https://thinkpad.tu-tailnet.ts.net,http://127.0.0.1:8002,http://localhost:8002
   COOKIE_SECURE=true
   NETWORK_KNOWN_DEVICES=thinkpad,pixel,macbook
   # Passkeys (ADR-0056): ligadas al nombre de Tailscale, el origen canónico acordado
   IAM_WEBAUTHN_RP_ID=thinkpad.tu-tailnet.ts.net
   IAM_WEBAUTHN_ORIGIN=https://thinkpad.tu-tailnet.ts.net
   ```

   Una passkey vale solo para el nombre con el que se registró. Las registradas con
   `localhost` dejan de servir: antes de cambiarlo, comprueba que tienes la app autenticadora o
   los códigos de recuperación. Después, regístralas de nuevo desde la URL de Tailscale
   (Ajustes → Seguridad), también en el propio ThinkPad.

   Después, recrea solo el backend. Los datos están en el volumen y no se pierden:

   ```powershell
   docker compose --profile agents --profile control up -d --build --no-deps backend
   ```

   Con `COOKIE_SECURE=true` la cookie solo viaja por HTTPS. Usa también la URL de Tailscale en el
   propio ThinkPad: Chrome y Edge aceptan cookies `Secure` en `http://localhost`, pero no en
   otras direcciones.
7. Vuelve a ejecutar `check`: debe terminar en «Sin problemas bloqueantes». En el Control Center
   → **Red privada**, los diagnósticos deben salir en verde.

`plan` imprime estos pasos con tu puerto y tu nombre de equipo. El panel muestra el mismo plan y
marca los pasos que ya están hechos.

## Control Center → Red privada

Muestra datos reales del agente, con la hora de la última lectura:

| Pestaña | Contenido |
|---|---|
| Resumen | Estado de Tailscale y de Serve, nodo, IP, URL privada, dispositivos, conectividad, alertas y plan de activación |
| Dispositivos | Equipos autorizados en la tailnet: nombre, IP, sistema, en línea, última actividad, si está en tu lista (`NETWORK_KNOWN_DEVICES`) y enlace a la consola de Tailscale |
| Servicios | NEXARO, Control Center, página de recuperación, Ollama, Docker y SQLite, con cómo se llega a cada uno |
| Diagnóstico | Agente al día, NEXARO en local, publicación del backend, Ollama sin exponer, Docker, Tailscale, certificados, Funnel, Serve, DNS, URL privada, origen permitido, cookies y dispositivos |
| Seguridad | Políticas, certificados y últimas operaciones del script (`operations.jsonl`) |

**Alertas** del monitor del Control Center:

| Alerta | Nivel |
|---|---|
| Funnel activo | CRITICAL |
| Serve publica otro destino | CRITICAL |
| Ollama expuesto | CRITICAL |
| La URL privada no responde | WARNING |
| Dispositivo no reconocido | WARNING |
| Agente sin actualizar | WARNING |

Si el agente deja de escribir, el panel marca los datos como antiguos pasados
`NETWORK_STALE_SECONDS` (180 s por defecto) y no los da por buenos.

## Gestión de dispositivos

- **Quitar un equipo o limitar a qué llega:** consola de Tailscale, **Machines**. Opcionalmente,
  una ACL que solo permita el puerto 443 del ThinkPad. NEXARO no guarda claves ni tokens de
  Tailscale, así que no puede hacerlo por ti.
- **Dispositivo perdido:** elimínalo en la consola y cambia tu contraseña en NEXARO desde Perfil →
  Contraseña, que cierra las demás sesiones.

## Diagnóstico

| Síntoma | Comprobación |
|---|---|
| El panel dice «Sin datos del agente» | La tarea no existe o no se ha ejecutado: `Get-ScheduledTask 'NEXARO Network Snapshot'`, o `install-task -Apply` |
| «Datos antiguos» | La tarea falla. Ejecuta a mano `pwsh -File .\scripts\remote_access.ps1 snapshot` y mira el error |
| «Serve publica otro destino» | `tailscale serve status`. Retíralo con `disable -Apply` y vuelve a hacer `enable -Apply` |
| La URL no carga en Android | Tailscale conectado en el móvil, ThinkPad encendido, Docker Desktop arrancado y `nexaro-backend` sano |
| Login remoto con 403 | Falta la URL de Tailscale en `ALLOWED_ORIGINS` (paso 6) |

## Recuperación

Ninguna operación de Tailscale puede dejarte sin acceso local:
- **Acceso local.** `http://127.0.0.1:<puerto>` en el ThinkPad sigue funcionando con Serve
  activado, retirado o con Tailscale desinstalado.
- **Retirar la publicación:** `pwsh -File .\scripts\remote_access.ps1 disable -Apply`.
- **Página de recuperación** del controller (`127.0.0.1:<CONTROLLER_PORT>`, ver
  [docs/CONTROL_CENTER.md](docs/CONTROL_CENTER.md)). Es independiente de la red privada y sirve para
  arrancar NEXARO aunque el backend esté parado.
- **Quitar el agente:** `pwsh -File .\scripts\remote_access.ps1 uninstall-task -Apply`.

## Seguridad

| Control | Cómo |
|---|---|
| Solo tus dispositivos | Cuenta de Tailscale propia; el panel marca los equipos fuera de `NETWORK_KNOWN_DEVICES` |
| Sin Internet | Serve, nunca Funnel; lo comprueban el script, el panel y una alerta crítica |
| Backend no expuesto | `127.0.0.1:<puerto>` (lo verifican `check`, el panel y `tests/unit/test_container_hardening.py`) |
| Ollama no expuesto | Sin `ports:` (lo verifican `check`, el panel y los tests) |
| Panel sin poder sobre la red | Solo lectura: `/api/control/network` no tiene escrituras (lo verifica un test) |
| Comandos del script | Argumentos separados, nunca una línea de shell; nombres de contenedor validados; `-Apply` para cambiar algo |
| Datos del agente | Solo campos concretos; sin claves de nodo ni identidades de usuario; el backend los vuelve a validar |
| Cookies | `COOKIE_SECURE=true`, `HttpOnly`, `SameSite=Strict` |
| CSRF | El backend exige `Origin` en `ALLOWED_ORIGINS` para cualquier escritura |
| Fuerza bruta | Ver la nota bajo esta tabla |

Detrás de Serve todos los clientes llegan como 127.0.0.1. Por eso el límite por IP
(`LOGIN_IP_MAX_ATTEMPTS=50`) es global; el límite por cuenta (5 intentos cada 15 min) sigue siendo
individual.

## Arranque tras reiniciar Windows

- **Docker Desktop** arranca al iniciar sesión si tienes activado *Settings → General → Start
  Docker Desktop when you sign in*. Los contenedores con `restart: unless-stopped` se levantan
  solos.
- **Tailscale** para Windows se ejecuta como servicio y conserva la configuración de Serve.
- **Sin iniciar sesión en Windows**, Docker Desktop no arranca y el acceso remoto no está
  disponible. Mientras tanto, el agente escribe que el backend no responde.

## Limitaciones conocidas

- **Activar o retirar Serve** se hace con el script, no desde el panel (ADR-0053).
- **El panel va hasta un minuto por detrás** del estado real; muestra siempre la hora de la
  lectura.
- **Sin gestión de dispositivos desde NEXARO.** Quitar o autorizar equipos se hace en la consola
  de Tailscale.
- **VERIFY en el ThinkPad:**
  - que la tarea S4U puede ejecutar `docker` y `tailscale` sin sesión iniciada;
  - que `tailscale serve status --json` responde sin privilegios de administrador.

  Si no es así, la tarea se puede registrar con «Ejecutar solo cuando el usuario haya iniciado
  sesión».
