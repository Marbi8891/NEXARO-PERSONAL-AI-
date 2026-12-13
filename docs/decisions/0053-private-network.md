# ADR-0053: NEXARO Private Network (Tailscale) con un agente de lectura en Windows

- **Estado:** Aceptada por el usuario (2026-12-07: «Agente de lectura» y rama sobre
  `feat/control-center`). Pendiente de revisión.
- **Fecha:** 2026-12-07
- **Relacionado:**
  - [REMOTE_ACCESS.md](../../REMOTE_ACCESS.md) y `scripts/remote_access.ps1`, que ya existían.
  - ADR-0052 (Control Center).

## Contexto

La integración que ya existía era un script de PowerShell (`check`, `plan`, `enable`, `disable`)
y su guía. Tailscale no se había activado. La auditoría encontró:

- **Puerto equivocado.** El script y la guía publicaban `127.0.0.1:8001`. En el ThinkPad,
  NEXARO está en `127.0.0.1:8002`, y el 8001 es otro servicio (`nexaro-prompt-library`).
  Ejecutar `enable -Apply` tal cual habría publicado en la tailnet el servicio equivocado.
- **Rutas antiguas.** La guía usaba `C:\Users\pc\NEXARO-PERSONAL-AI-`; la copia de trabajo actual
  es `C:\Users\pc\NEXARO-main`.
- **Detección frágil de Funnel.** Se buscaba texto en la salida de `tailscale serve status`, en
  lugar de leer su JSON.
- **El backend no puede hablar con Tailscale.** Corre en un contenedor Linux de Docker Desktop.
  El cliente de Tailscale, su API local y Serve viven en Windows: el contenedor no puede ejecutar
  `tailscale.exe` ni llegar a su API.
- **Rust:** los crates (`nexaro-breaker`, `nexaro-contracts`, `nexaro-router`) no tratan
  conectividad. Este módulo lee un archivo y aplica reglas: Python basta y no se duplica lógica.

## Opciones

| | Opción | Problema |
|---|---|---|
| **A** | **Agente de lectura: una tarea programada en Windows escribe el estado real en un archivo que el backend lee en solo lectura** | El panel no puede activar ni desactivar Serve: lo hace el propietario con el script |
| B | Agente con acciones: servicio local con token al que el backend pide cambios | Otro componente privilegiado en Windows, con su API, su token y su superficie de ataque |
| C | Tailscale en un contenedor, como un nodo nuevo | Cambia la arquitectura (el servidor deja de ser el Tailscale de Windows) y necesita una clave de autenticación en `.env` |

## Decisión

**A.** Las piezas:

1. **Agente (`remote_access.ps1 snapshot`)**, lanzado cada minuto por una tarea programada.
   - Lee `tailscale status --json` y `tailscale serve status --json`, y los puertos de Docker.
   - Comprueba la salud local, la resolución DNS del nombre de la tailnet y la URL HTTPS de Serve
     desde el propio Windows.
   - Escribe `status.json` en `%USERPROFILE%\NEXARO-Network`, con escritura atómica.
   - Solo guarda campos concretos: sin claves, sin tokens y sin el usuario de Tailscale.
2. **Backend.** Monta esa carpeta en `/network:ro` y valida el archivo: tamaño, versión de
   esquema, tipos y antigüedad. Calcula los diagnósticos con su propia configuración
   (`ALLOWED_ORIGINS`, `COOKIE_SECURE`). Expone `GET /api/control/network` y `GET
   /api/control/network/plan`, solo para administradores y sin escrituras. Genera alertas desde el
   monitor del Control Center.
3. **Operaciones que cambian la red** (`enable`, `disable`, `install-task`, `uninstall-task`).
   - Las hace el propietario con el script y `-Apply`.
   - El panel le prepara los comandos exactos con el puerto real.
   - Cada operación queda en `operations.jsonl`, que el panel muestra.
4. **Puerto.** El script ya no supone 8001. Lo detecta en este orden: puerto publicado del
   contenedor `nexaro-backend`, `NEXARO_PORT` de `.env` y, por último, 8001.
5. **Funnel.** Se detecta en el JSON (`AllowFunnel`). `enable` se niega si está activo, y el panel
   abre una alerta crítica.

## Consecuencias

- **Lo que no se puede romper.** El panel no puede dejar NEXARO inaccesible, porque no cambia la
  red. Y el acceso local (`127.0.0.1:<puerto>`) no depende de Tailscale: Serve solo añade un
  proxy. Ese acceso local, junto con la página de recuperación del controller (ADR-0052), es el
  camino de recuperación.
- **Datos con retraso.** El panel muestra datos de hasta un minuto de antigüedad, con su hora.
  Pasados `NETWORK_STALE_SECONDS`, el panel lo dice y no los da por buenos.
- **Gestión de dispositivos.** Quitar un equipo o cambiar sus permisos se hace en la consola de
  Tailscale, porque no hay API ni claves en NEXARO. El panel enlaza a ella y marca los equipos
  que no estén en `NETWORK_KNOWN_DEVICES`.
- **VERIFY en el ThinkPad.** Falta comprobar dos cosas: que la tarea S4U puede usar `docker` y
  `tailscale` sin sesión iniciada, y que `tailscale serve status --json` responde sin
  privilegios de administrador.
