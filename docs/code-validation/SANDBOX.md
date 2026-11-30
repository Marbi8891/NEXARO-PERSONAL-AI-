# Sandbox de ejecución de código (ADR-0041, Fase 3)

## Arquitectura

```text
backend (sin socket) ──HTTP + token──► nexaro-runner ──HTTP──► docker-proxy ──► /var/run/docker.sock
        red interna runner_net              red interna docker_api        (solo API de contenedores)
                                                   │
                                                   ▼
                                  contenedor efímero por ejecución (se borra siempre)
```

| Pieza | Qué hace | Aislamiento |
|---|---|---|
| `packages/code_validation/sandbox.py` | Cliente: envía archivos al runner y convierte el resultado en `ExecutionResult` | El backend nunca ejecuta código ni ve Docker |
| `apps/runner/nexaro_runner` | API interna (`/health`, `POST /run`); construye el contenedor con opciones fijas | Sin puertos, token, `read_only`, `cap_drop: ALL`, 256 MB, 64 procesos |
| `docker-proxy` | Único con el socket; solo deja pasar la API de contenedores | `IMAGES`, `EXEC`, `NETWORKS`, `VOLUMES`, `BUILD`... cerrados |
| `infrastructure/sandbox` | Imagen `nexaro-sandbox-python:1`: Python 3.12 + pytest + ruff fijados, sin pip | — |

Cada ejecución: `--network none`, raíz de solo lectura, uid 65534, sin capacidades,
`no-new-privileges`, memoria sin swap (512 MB), 1 CPU, 64 procesos, `/tmp` tmpfs `noexec` de 64 MB,
`ulimit fsize` 16 MB, sin montajes ni dispositivos, timeout dentro (grupo de procesos) y fuera
(`wait` + `kill`), y `DELETE ?force` en un `finally`. Al arrancar, el runner borra contenedores
huérfanos con la etiqueta `nexaro.sandbox=1`.

## Activarlo (Windows / PowerShell 7)

```powershell
docker build -t nexaro-sandbox-python:1 infrastructure/sandbox
# En .env: NEXARO_RUNNER_TOKEN=<48 caracteres hex aleatorios>
[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24))
docker compose -f compose.yaml -f compose.sandbox.yaml up -d --build
docker compose -f compose.yaml -f compose.sandbox.yaml ps      # runner «healthy»
```

Sin `compose.sandbox.yaml` todo sigue igual que antes: el stack por defecto no tiene runner, proxy
ni socket (lo comprueba `tests/unit/test_compose_sandbox.py`).

## Verificación realizada (2026-11-30)

Entorno: Docker 29.9 real. Docker Hub, GHCR y Quay no eran accesibles, así que las imágenes se
construyeron con bases locales; lo que cambia respecto a tu máquina se dice en cada fila.

| Qué | Cómo | Resultado |
|---|---|---|
| Dockerfile del sandbox | `infrastructure/sandbox/Dockerfile` tal cual, solo con `FROM` cambiado a una base local con Python 3.12 y `apt-get` vacío | Se construye: pytest **9.2.0** y ruff **0.17.6** instalados, pip desinstalado, `run.py` 0444, uid 65534, `CMD` correcto |
| Aislamiento y límites | `tests/security/test_sandbox_isolation.py` con esa imagen | 9/9: sin red ni DNS (solo `lo`), sin socket ni montajes, sin secretos, raíz de solo lectura, uid 65534, `/tmp` noexec; timeout, OOM, fork bomb y disco limitados; punta a punta y bucle de autocorrección `VERIFIED` |
| Formato JSON de ruff 0.17.6 | Ejecución real con F401, B006 y F821 | Código, mensaje, archivo relativo y línea correctos |
| Proxy (reglas) | `haproxy.cfg.template` **oficial** de Tecnativa (commit `1d29662`) con HAProxy 2.8 y las variables de este archivo | Permitido: listar, crear, start, wait, kill, json, logs, delete. Bloqueado (403): imágenes y pull, `exec/*/start`, info, eventos, volúmenes, build, redes, system; también con prefijo de versión y ruta codificada (`%69mages`) |
| Proxy sin capacidades | HAProxy como root con `CapEff` 0 y `no-new-privs` | Abre el socket (es su propietario) y filtra igual: `cap_drop: ALL` es válido |
| Cadena runner → proxy → Docker | Tests de seguridad con `NEXARO_TEST_RUNNER_DOCKER_HOST=tcp://…` | 9/9; el proxy registró 60 peticiones y 0 denegadas; con el proxy parado, `ConnectError` |
| `docker compose up` del stack | `compose.yaml` + `compose.sandbox.yaml` **sin modificar** + un override que solo fija imágenes locales (backend y runner desde el `Dockerfile` del repo con `FROM` local; proxy con los archivos de Tecnativa sobre HAProxy de Ubuntu) | Los tres arrancan; backend y runner *healthy*. Backend → runner sí, backend → proxy no (ni resuelve). Runner → proxy sí, runner → Internet no. Solo el proxy tiene el socket. `POST /api/code/validate` con sesión → `VERIFIED`, 4/4 tests reales en ~1 s, logs disponibles, 0 contenedores huérfanos. Al reiniciar el runner, borra un huérfano a través del proxy |
| Migración 23 en PostgreSQL | `pgserver` (Python 3.12, como CI) | Aplica; paridad de esquema SQLite ↔ PostgreSQL; CHECK de estado; cascada al borrar la conversación |
| CI completo | Python 3.12, `requirements/dev.txt`, `NEXARO_REQUIRE_POSTGRES=1`, cobertura | ruff, mypy (configuración de CI), 1271 tests, cobertura 93,6 % (umbral 80 %) |

**Fallo encontrado y corregido:** el proxy escucha por defecto en `[::]:2375`; sin IPv6 en el
contenedor HAProxy no arranca y entra en bucle de reinicio. `DISABLE_IPV6: "1"` lo evita (las
redes internas son IPv4).

### Sin verificar (y por qué)

- **Base Debian por digest y su `apt-get upgrade`**: necesitan Docker Hub. Primera prueba en tu
  máquina: `docker build -t nexaro-sandbox-python:1 infrastructure/sandbox`.
- **Imagen real de `tecnativa/docker-socket-proxy`**: se probaron su configuración y su script de
  arranque oficiales, no su binario de HAProxy (rama LTS en Alpine). Fíjala por digest tras
  descargarla.
- **Docker Desktop en Windows**: la documentación de Docker usa `-v /var/run/docker.sock:…` como
  patrón soportado en Desktop (Hyper-V y WSL 2). Dentro del contenedor el socket aparece como
  `root:root`, que no afecta porque el proxy corre como root. Si tienes **Enhanced Container
  Isolation** (planes Business) activado, bloquea montar el socket salvo imágenes permitidas.
  Comprobación: `docker compose -f compose.yaml -f compose.sandbox.yaml ps` → proxy `Up` sin
  reinicios.
- **Ollama real** (`qwen2.5-coder:3b`): latencia, tasa de corrección y si el presupuesto de
  contexto basta. Los pesos del modelo no eran descargables y una medición aquí no
  representaría al ThinkPad.

## Límites conocidos (riesgos aceptados)

- **Con `CONTAINERS=1` pasa todo `/containers/*`**: también crear un *exec* (`POST
  /containers/{id}/exec`), aunque arrancarlo (`/exec/{id}/start`) está bloqueado. `ALLOW_START` y
  `ALLOW_STOP` no restringen nada con `CONTAINERS=1`.
- **El runner y el backend comparten `runner_net`**: el runner puede abrir una conexión al
  backend; sin sesión ni clave no puede hacer nada con ella.
- **Limpieza inicial**: si el runner arranca antes que el proxy, la limpieza de huérfanos de ese
  arranque falla (queda en el log) y se hace en el siguiente; las ejecuciones no se ven afectadas.
- **El proxy filtra rutas, no el contenido.** Quien controle el runner podría pedir un contenedor
  privilegiado. Mitigación: runner sin puertos, en redes internas, con token, sin privilegios y
  con la especificación del contenedor fija en código (`test_request_cannot_change_isolation`).
- **El resultado lo produce el propio código evaluado.** pytest corre con el mismo usuario que el
  código, así que un código hostil podría falsear su resultado (p. ej. con un `conftest.py`).
  El sandbox protege al anfitrión; el caso cubierto es un modelo que se equivoca, no uno que
  ataca su evaluación. El nonce evita que una salida con el mismo formato se tome por el informe.
- **Sin red no hay dependencias.** Solo biblioteca estándar + pytest. Los imports de otros
  paquetes se detectan antes (`missing_dependency`) y el código no se envía.
- **Tamaño:** ≤ 120 KB codificados por ejecución (límite de una variable de entorno en Linux).
- `scripts/quality_eval.py` mantiene su sandbox por CLI: es una herramienta del anfitrión con otro
  uso (evaluar modelos); unificarlo no aporta nada hoy.
