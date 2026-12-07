# Ejecución de procesos del runtime de agentes (APEX M3)

Estado: **ejecución disponible solo a través del servicio aislado `executor`**, que se elige
en la opción B ([ADR-0051](../decisions/0051-agent-executor-service.md)) y se describe en
[AGENT_EXECUTOR.md](AGENT_EXECUTOR.md).

- **Desactivada por defecto.** Hacen falta `AGENT_EXECUTION_ENABLED=true` y el perfil
  `agents`.
- **El backend nunca crea procesos.** Solo el ejecutor llama a `run_bounded`, y un test lo
  impide en cualquier otro módulo.

Este documento describe la capa de ejecución acotada. La sección «Por qué no es un sandbox» se
refiere a usar `run_bounded` directamente en el backend; ese caso queda descartado.

## Qué corrige

En la revisión de la PR #93 (documentada en la PR #130), el hallazgo **R3** señalaba dos
problemas de `subprocess.run(capture_output=True, timeout=300)`:

1. **Salida sin límite.** Acumulaba en memoria toda la salida antes de recortarla. Un
   `yes` o un test muy verboso bastaba para agotar la memoria del backend.
2. **Descendientes vivos tras el timeout.** El timeout solo mataba al hijo directo; sus
   descendientes seguían vivos y con los pipes abiertos.

## Garantías de `run_bounded`

Todas tienen test en `tests/unit/test_agent_process.py`.

| Control | Cómo | Test |
|---|---|---|
| Sin shell | `argv` explícito; los metacaracteres se pasan literales | `test_no_shell_interpretation` |
| Entorno limpio | Entorno explícito mínimo (`safe_env`); nada del backend se hereda | `test_environment_is_not_inherited` |
| Salida acotada | Lectura en streaming con `selectors`; como máximo `max_output_bytes` por flujo; al superarlo, se mata el proceso y el resultado queda `truncated` | `test_output_is_capped_and_process_killed`, `test_stderr_is_capped_independently` |
| Plazo de reloj | Al vencer, SIGKILL a todo el grupo de procesos | `test_timeout_kills_process_and_grandchildren` |
| Sin descendientes huérfanos | Nueva sesión (`start_new_session`); el grupo se mata siempre al terminar; 0,5 s de gracia si un nieto retiene los pipes | `test_background_grandchild_holding_pipes_does_not_hang` |
| CPU | `RLIMIT_CPU` | `test_cpu_limit` |
| Memoria | `RLIMIT_AS`, 512 MiB por defecto | `test_memory_limit` |
| Tamaño de archivo escrito | `RLIMIT_FSIZE` | `test_file_size_limit` |
| Descriptores / core dumps | `RLIMIT_NOFILE`; `RLIMIT_CORE=0` | `test_core_dumps_disabled_and_nofile_applied` |
| Sin stdin | `/dev/null` | `test_stdin_is_closed` |

Los límites se aplican dentro del hijo con un pequeño lanzador (`python -I -S`) que llama a
`setrlimit` y luego a `execvp`. Se evita `preexec_fn` porque no es seguro en un proceso con
hilos, y el backend usa hilos.

**Código de salida.** Cuando el proceso muere por una decisión nuestra (timeout o salida
truncada), `exit_code` es `None`. Así no se confunde con un fallo del propio comando.

## Por qué no es un sandbox (lo que falta)

`run_bounded` limita **recursos**, no **privilegios**. El proceso hijo:

- **Archivos.** Corre con el mismo usuario que el backend, así que puede leer todo lo que el
  backend lee, incluida la base de datos SQLite del volumen `/data`.
- **Red.** Tiene la misma red que el backend: puede llegar a Ollama, a la red de Docker y a
  internet.
- **Grupo de procesos.** Puede escapar del grupo llamando a `setsid`. En ese caso el kill
  de grupo ya no lo alcanza; solo lo frena el `pids_limit: 200` del contenedor.
- **Número de procesos.** Comparte con el backend el `pids_limit: 200` y el `mem_limit: 1g`
  del contenedor. Un fork bomb no tumba el host, pero sí puede dejar sin servicio al
  backend. `RLIMIT_NPROC` no sirve aquí: cuenta todos los hilos del usuario, incluidos los
  del backend, y solo tiene sentido con un uid dedicado.

### Requisitos antes de habilitar herramientas mutadoras

Lo exige el prompt APEX: «Si no existe un sandbox suficientemente seguro, mantén desactivada
la ejecución de herramientas mutadoras». Hace falta, como mínimo:

1. **Aislamiento.** Un proceso o contenedor separado del backend, con uid propio y sin
   acceso al volumen de datos. Solo se monta el workspace del proyecto (M1), y nada más.
2. **Red.** Sin red (`--network none`) salvo una allowlist explícita.
3. **Sistema de archivos.** Raíz de solo lectura, `cap_drop: ALL`, `no-new-privileges` y un
   perfil seccomp.
4. **Recursos.** Un cgroup propio, con `pids` y `memory`, que limite al grupo entero sin
   afectar al backend.
5. **Aprobación.** Cada ejecución consume una aprobación de M2 (`consume`) ligada a la
   operación exacta: `argv`, workspace y límites.

**Opciones** (DECISION REVIEW pendiente):

- **A.** Contenedor efímero por ejecución lanzado por el backend. Es lo más simple, pero
  requiere dar al backend acceso al socket de Docker, lo que equivale a root en el host.
  **No recomendado**.
- **B.** Un servicio ejecutor separado en compose, sin red y con su propio uid, que recibe
  peticiones firmadas.
- **C.** gVisor o bubblewrap dentro de un servicio ejecutor.

La elección afecta a la seguridad y a la infraestructura: **NEEDS_HUMAN**.

## Estado

| Elemento | Estado |
|---|---|
| Ejecución acotada (`run_bounded`) | Implementada y probada |
| Landlock por ejecución (`FsPolicy`) | Implementada y probada |
| Sandbox: servicio `executor`, opción B | Implementada y probada en contenedores; VERIFY en Docker Desktop |
| Herramientas mutadoras | Solo `python.run` y `python.unittest`, con aprobación por operación y desactivadas por defecto |
