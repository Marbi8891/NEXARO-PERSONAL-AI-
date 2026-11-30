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
# En .env: NEXARO_RUNNER_TOKEN=<48 caracteres aleatorios>
-join ((48..57)+(97..122) | Get-Random -Count 48 | ForEach-Object {[char]$_})
docker compose -f compose.yaml -f compose.sandbox.yaml up -d --build
docker compose -f compose.yaml -f compose.sandbox.yaml ps      # runner «healthy»
```

Sin `compose.sandbox.yaml` todo sigue igual que antes: el stack por defecto no tiene runner, proxy
ni socket (lo comprueba `tests/unit/test_compose_sandbox.py`).

## Verificación realizada (2026-11-30)

Con Docker 29.9 real y una imagen de pruebas equivalente (Python 3.13, pytest 9.1.1, ruff 0.16.9:
Docker Hub no era accesible desde el entorno de desarrollo, así que la imagen del Dockerfile
**no se ha construido todavía**; VERIFY en el ThinkPad):

| Caso | Resultado |
|---|---|
| Tests reales (3 pasan, 1 falla) | Conteo exacto desde el JUnit de pytest; ~1,1 s por ejecución |
| Red / DNS / interfaces | Sin conexión ni DNS; solo `lo` |
| Socket de Docker, montajes del host, secretos en el entorno | Ausentes |
| Escritura en `/etc`, `/opt`, `/usr`, `/` | Denegada (raíz de solo lectura) |
| Usuario | uid/euid 65534 |
| Ejecutable en `/tmp` | Denegado (`noexec`) |
| Bucle infinito (timeout 5 s) | Cortado a los 5 s |
| Memoria sin límite | OOM killer, `oom_killed: true` |
| Fork bomb | Frenada por `pids_limit` |
| 200 MB a disco / a stdout | Cortado por `ulimit fsize` |
| Contenedores al terminar | 0 en todos los casos (también tras timeout y fallo al arrancar) |

Mutaciones: con raíz escribible, usuario root o red `bridge`, los tests de
`tests/security/test_sandbox_isolation.py` fallan. Para ejecutarlos:
`NEXARO_TEST_SANDBOX_IMAGE=nexaro-sandbox-python:1 pytest tests/security/test_sandbox_isolation.py`
(se omiten sin Docker o sin la imagen).

## Límites conocidos (riesgos aceptados)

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
- Imagen del proxy sin fijar por digest (ASSUMPTION): fíjala tras la primera descarga.
- Docker Desktop en Windows: la ruta `/var/run/docker.sock` dentro de contenedores Linux es la
  documentada, pero **VERIFY** en el ThinkPad.
