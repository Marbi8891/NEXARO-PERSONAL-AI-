# Servicio ejecutor de agentes (APEX M3, opción B)

La decisión está en [ADR-0051](../decisions/0051-agent-executor-service.md). La ejecución acotada
de cada proceso está en [AGENT_EXECUTION.md](AGENT_EXECUTION.md).

## Flujo de una ejecución

```
navegador --(sesión + Origin)--> backend (uid 10001, red, /data)
  1. proyecto propio (BD) y workspace provisionado
  2. operación tipada -> argv (operations.py; nada de comandos libres)
  3. consume la aprobación de M2 para EXACTAMENTE esa operación (atómico, un solo uso)
  4. --(socket Unix, volumen nexaro_executor)--> executor (uid 10002, sin red, sin /data)
       a. SO_PEERCRED: solo el uid 10001
       b. workspace = clave sha256 (nunca una ruta); no puede ser un enlace
       c. programa en la lista cerrada (python3); límites dentro de los máximos
       d. run_bounded: Landlock + rlimits + plazo + salida acotada + entorno limpio
  5. auditoría agent_execution.run (sin argumentos ni salida)
```

## Activarlo (cuando decidas desplegarlo)

1. En `.env`, añade `AGENT_EXECUTION_ENABLED=true`.
2. Arranca con el perfil `agents`: `docker compose --profile agents up -d --build`.
3. Comprueba la atestación del sandbox: `GET /api/agent/execution` debe devolver
   `"verified": true`. También aparece en el log de arranque de `nexaro-executor`.

Si cualquier comprobación falla, el ejecutor rechaza todas las ejecuciones. El caso más
probable es que el kernel de Docker Desktop no ofrezca Landlock.

## Interfaz

Está en el detalle de cada proyecto, en la tarjeta «Workspace» (`frontend/js/views/project-workspace.js`).

**Flujo de una ejecución.**

1. **Diálogo.** Muestra el comando exacto que se va a ejecutar, por ejemplo `python3 ./src/main.py`.
2. **Si se pulsa «Aprobar y ejecutar»:**
   1. `POST /approvals` crea la aprobación para exactamente esa operación.
   2. `POST /approvals/{id}/approve` la decide; exige sesión de navegador y `Origin` válido.
   3. `POST /executions` la consume en el servidor.
3. **Si se cancela,** no se crea ninguna aprobación.

**Qué no puede hacer el navegador.** No puede saltarse ningún paso ni reutilizar una aprobación con otros parámetros: lo impide el servidor.

**Cuándo no se ofrece «Ejecutar».** Si la ejecución está desactivada o la atestación no está verificada, la tarjeta lo explica y no muestra el botón.

**Tests de extremo a extremo** (`tests/frontend/e2e.mjs`).

- **Servidor de pruebas.** Si el kernel ofrece Landlock, arranca un ejecutor real.
- **Qué cubre el test:**
  - cancelar no crea aprobación;
  - la ejecución muestra la salida;
  - el archivo que crea el programa aparece;
  - la aprobación queda `used` con los parámetros exactos.
- **Sin Landlock,** comprueba el aviso de bloqueo.

## Atestación al arranque

| Comprobación | Qué demuestra |
|---|---|
| `not_root` | El ejecutor no corre como root |
| `uid_differs_from_backend` | Su uid es distinto del uid del backend |
| `no_network` | Solo existe la interfaz `lo` |
| `no_data_volume` | En `/data` no hay montado ningún volumen ni bind, y tampoco hay contenido. La imagen crea `/data` vacío para el backend; eso no expone nada. Hasta el 2026-12-07 solo se comprobaba si existía, y en el primer despliegue real eso bloqueó toda ejecución: fallo cerrado, corregido en la PR posterior a #137. |
| `workspace_root_is_dir` | La raíz de los workspaces es un directorio real, no un enlace |
| `landlock_enforced` | Una sonda con la misma política que un trabajo real no puede leer un archivo hermano ni el `/proc/<pid>/environ` del ejecutor, ni enviarle señales. Así se demuestra la aplicación real de Landlock, no solo que el kernel diga ofrecerlo |

## Verificación en contenedores reales (2026-12-06)

**Montaje.** Se usó el servicio `executor` del `compose.yaml` real, cambiando solo la imagen. En
este entorno Docker Hub está bloqueado, así que la imagen base se construyó a partir de Python
3.12 del sistema; sobre ella se aplicaron los mismos uid, grupo y permisos de directorio que en
el `Dockerfile`. Un segundo contenedor, con uid 10001, hizo de backend usando el código real de
M1 y el cliente.

- **Arranque.** Atestación con las 6 comprobaciones en verde, bajo el perfil seccomp por defecto
  de Docker.
- **Accesos denegados a un trabajo:**
  - leer el workspace de otro proyecto;
  - listar `/workspaces`;
  - leer `/app`;
  - leer `/proc/1/environ` del ejecutor;
  - enviar señales al ejecutor;
  - abrir una conexión de red;
  - escribir en `/tmp`.
- **Accesos permitidos:** escribir en su propio workspace. El backend lee después el resultado
  por la API de M1, con el archivo en 0660.
- **Fork bomb:** la cortan `RLIMIT_NPROC` y el `pids_limit` del contenedor. El siguiente trabajo
  se ejecutó con normalidad.
- **`sh -c id`:** rechazado con `program_not_allowed`.
- **Healthcheck:** `healthy`, sin reinicios.

**Verificado después:**

- **El `Dockerfile` real construye.** Lo comprobó el job `docker` de la CI de la PR #136.
- **Docker Desktop (WSL2) del usuario ofrece Landlock ABI 7.** Comprobado el 2026-12-07 con
  `python:3.12-slim` y el seccomp por defecto. Incluye el aislamiento de señales (ABI ≥ 6).

Falta la atestación del servicio desplegado (`GET /api/agent/execution`), que se ve al
activarlo.

## Riesgos que quedan

| Riesgo | Mitigación actual | Pendiente |
|---|---|---|
| Un trabajo llena el disco del volumen de workspaces | `RLIMIT_FSIZE` limita cada archivo a 16 MiB; el tiempo está acotado (≤120 s); la cuota de M1 bloquea las escrituras posteriores por la API | Cuota del volumen o comprobación de uso tras cada trabajo |
| Un trabajo se conecta al socket del ejecutor | `SO_PEERCRED` rechaza su uid (10002); la conexión muere con el trabajo | Que Landlock cubra los sockets con nombre (ABI futura) |
| Un trabajo largo bloquea a los demás | Ejecución de una en una, plazo máximo de 120 s y timeout del cliente | Cola con prioridad o varios ejecutores, si hace falta |
| Escape del kernel | Contenedor sin capacidades, `no-new-privileges`, seccomp por defecto y Landlock | gVisor (opción C), si cambia el modelo de amenaza |
| Aprobación gastada sin ejecución | Si el ejecutor no responde, la aprobación queda usada (fallo cerrado) y se audita `failure` | Ninguno: es intencionado |

## Tests

| Archivo | Tests | Qué cubre |
|---|---|---|
| `tests/unit/test_agent_executor.py` | 23 | Protocolo, uid ajeno, validación, symlink, límites, entorno, atestación y una sonda que falla sin Landlock |
| `tests/unit/test_agent_operations.py` | 15 | `argv` construido por el servidor; rechazos |
| `tests/unit/test_agent_process.py` | 28 | Incluye confinamiento por Landlock y aislamiento de señales |
| `tests/integration/test_agent_executions_api.py` | 11 | Cadena completa con ejecutor real: un solo uso, parámetros cambiados, pendiente o rechazada, ajeno, otro workspace, origin, 503 |
| `tests/integration/test_agent_executions_disabled.py` | 1 | Desactivado por defecto: 404 y la aprobación queda intacta |
| `tests/unit/test_compose_stack.py` | — | El servicio es opcional (perfil `agents`), sin red, con uid 10002 y sin `/data` |

**Intérprete en los tests.** El runner de GitHub (Ubuntu 26.04) no tiene un `python3` dentro de
`/usr` que el PATH seguro encuentre, así que Landlock denegaba su `exec`: la primera CI de la PR
falló por eso. La política por defecto no se amplía. Los tests declaran su intérprete y su
prefijo (`tests/agent_sandbox.py`) con `ExecutorConfig.search_path` y `extra_read_only`. En el
contenedor no hace falta, porque Python está en `/usr/local`.

Los tests que necesitan Landlock se omiten si el kernel no lo ofrece. En la CI de Linux deben
ejecutarse (VERIFY en la primera ejecución de la PR).
