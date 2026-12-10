# NEXARO AI APEX CORE: informe de implementación

- **Fecha:** 2026-12-06
- **Base:** `main` en `a9264a5`, tras la PR #129 (router por temática).
- **Ramas y PR de este trabajo:** se abrieron como draft. El 2026-12-07 el usuario autorizó
  fusionarlas en orden: #132, #133, #134 y #136 ya están en `main` (merge commits, CI en verde
  antes de cada fusión), y después este informe (#135).

  | Hito | PR | Rama |
  |---|---|---|
  | M1 | #132 | `feat/agent-runtime-workspace-api` |
  | M2 | #133 | `feat/agent-runtime-approvals` |
  | M3 | #134 | `feat/agent-runtime-execution` |
  | M3, opción B (servicio ejecutor; integra #132-#134) | #136 | `feat/agent-runtime-executor` |
  | Este informe | — | `docs/apex-implementation-report` |

- **Regla aplicada:** nada se fusionó sin autorización expresa; `main` no se tocó directamente
  y no se ha desplegado
  nada. Tampoco se han tocado secretos ni datos reales.

> ASSUMPTION: los títulos de las 16 secciones siguen el orden de los hitos del prompt APEX
> (auditoría, M1-M9, estado, riesgos, verificación); el prompt no fijaba sus nombres exactos.

## 1. Resumen ejecutivo

Los tres hallazgos que bloqueaban el runtime de agentes de la PR #93 (R1, R2 y R3, revisión de
la PR #130) tienen ya una corrección implementada y probada, cada una en su propia PR draft.

- **R1, workspace común:** M1 crea un workspace aislado por proyecto (#132).
- **R2, bandera `approved` del cliente:** M2 añade aprobaciones en el servidor, de un solo
  uso y ligadas a la operación exacta (#133).
- **R3, captura sin límite:** M3 añade ejecución acotada en salida, tiempo y recursos (#134).

**Actualización (2026-12-06, decisión del usuario: opción B).** El sandbox ya existe en la PR
#136. Es un servicio `executor` separado:

- **Contenedor:** sin red, con uid propio y sin el volumen de datos.
- **Por ejecución:** Landlock.
- **Arranque:** el servicio comprueba su propio sandbox; si algo falla, no ejecuta nada.

Está probado en contenedores reales. Admite dos operaciones tipadas, `python.run` y
`python.unittest`, y cada una necesita una aprobación de M2. La ejecución sigue **desactivada
por defecto**.

M4 y M6 a M8 no se han tocado en esta tanda: la sección 14 da su estado real según el código.

## 2. Alcance y método

En cada hito se siguió el mismo proceso:

1. auditar el código real;
2. hacer el cambio mínimo en una rama independiente desde `main`;
3. escribir tests, ejecutarlos y corregir lo que fallara;
4. pasar ruff y mypy;
5. revisar la seguridad y documentar;
6. revisar el diff, abrir una PR draft y comprobar la CI.

Toda la validación local se hizo con Python 3.12 y la suite completa. PostgreSQL fue
obligatorio (`NEXARO_REQUIRE_POSTGRES=1`) cuando había migraciones. Los resultados de CI de la
sección 16 son los observados en GitHub Actions. Ningún resultado es estimado.

## 3. Estado inicial (auditoría M0)

- **`main` (`a9264a5`).**
  - Monolito modular: FastAPI, SQLite/PostgreSQL y Ollama, con un gateway como único camino a
    los modelos.
  - Router por temática (ADR-0049) con port Rust de solo lectura, verificado por fixtures y
    fuzz diferencial.
  - Hoja de ruta APEX previa en `docs/APEX/`. El hito A9 («cadena de acción») estaba marcado
    *Blocked: NEEDS_HUMAN*.
- **PR #93 (`security/agent-runtime-audit`).**
  - Va 58 commits por delante y 137 por detrás de `main`, y su job de calidad falla.
  - **No es fusionable.** Se porta de forma selectiva.
  - Usa las migraciones 23 y 24, que colisionan con la 23 de M2.
- **PR #130.** Revisión documental de #93, con los hallazgos bloqueantes R1-R3.
- **PR #132.** Abierta por otra sesión como base de M1. Se continuó sobre ella sin reescribir
  sus commits.

## 4. Pull requests

| PR | Contenido | Estado | CI |
|---|---|---|---|
| #93 | Runtime de agentes original | Abierta; no fusionar | Calidad en rojo (anterior) |
| #130 | Revisión de #93 | Draft | — |
| #132 | M1 workspaces | Fusionada (`e6b5c87`) | Verde |
| #133 | M2 aprobaciones | Fusionada (`6066f5f`) | Verde |
| #134 | M3 ejecución acotada | Fusionada (`7b54fc4`) | Verde |
| #136 | M3 opción B, servicio ejecutor | Fusionada (`aada577`) | Verde |

## 5. M1: aislamiento de workspaces (#132)

**Qué hace.**

- **Ubicación.** Cada proyecto tiene un directorio `sha256(owner\0project)` bajo
  `AGENT_WORKSPACE_ROOT`.
- **Rutas.** Cada operación recorre la ruta desde un descriptor de directorio con
  `O_NOFOLLOW` y `dir_fd`, así que un enlace simbólico plantado no sirve para escapar.
- **Escritura.** Es atómica (`O_EXCL` y luego `rename`), con permisos 0700 para directorios y
  0600 para archivos.
- **Límites.** Tamaño por archivo, cuota y número de entradas.
- **API.** Seis rutas bajo `/api/projects/{id}/workspace`.
  - La propiedad del proyecto se comprueba en la BD en cada petición; un proyecto ajeno
    devuelve 404.
  - Las mutaciones exigen `Origin` válido y se auditan sin contenido.

**Tests.**

- 35 unitarios.
- 17 de integración: usuarios cruzados en las 6 rutas, proyectos cruzados, traversal (también
  codificado en la URL), symlinks, límites, binarios, origin y auditoría.
- Las 6 rutas se añadieron al inventario de aislamiento.

**Documentación.** `docs/security/AGENT_WORKSPACES.md`.

## 6. M2: motor de aprobaciones (#133)

**Qué hace.**

- **Tabla y migración.** Tabla `agent_approvals`: migración 23 para SQLite y PostgreSQL, con
  CHECK y triggers.
  - Un trigger exige que el proyecto sea del solicitante.
  - Otro trigger hace inmutable la operación aprobada.
  - Borrar el proyecto borra en cascada sus aprobaciones.
- **Digest.** SHA-256 de la operación canónica: usuario, proyecto, herramienta, operación y
  parámetros.
- **Ciclo de vida.**
  - Pedir: el cliente crea una aprobación `pending`.
  - Decidir: solo la persona propietaria, con sesión de navegador y `Origin` válido, una sola
    vez y antes de caducar.
  - Consumir: solo el servidor, con un `UPDATE` condicional atómico.
- **Sin consumo por HTTP.** No hay ruta HTTP para consumir: una bandera `approved` enviada por
  el cliente no sirve de nada.

**Tests.**

- 28 unitarios: replay, caducidad, cada cambio de parámetros, ajenos, 8 hilos concurrentes con
  exactamente un ganador, inmutabilidad y cascada.
- 8 de integración.

**Documentación.** ADR-0050 y `docs/security/AGENT_APPROVALS.md`.

## 7. M3: runtime de ejecución acotada (#134)

**Qué hace.** `run_bounded`:

- **Sin shell.** Entorno explícito mínimo.
- **Salida.** Se lee en streaming, con un tope por flujo.
- **Plazo.** Al vencer, SIGKILL al grupo de procesos completo.
- **Límites del kernel.** `RLIMIT_CPU`, `RLIMIT_AS`, `RLIMIT_FSIZE`, `RLIMIT_NOFILE` y
  `RLIMIT_CORE=0`, aplicados por un lanzador antes de `exec`.

**Uso.** Ningún módulo de `apps`, `products` ni `packages` lo usa, y un test lo impide.

**Tests.** 26, estables en 3 ejecuciones.

**No es un sandbox.** El hijo comparte con el backend:

- el usuario;
- la red;
- el volumen de datos;
- el `pids_limit` y el `mem_limit` del contenedor.

Puede además escapar del grupo de procesos con `setsid`.

**Documentación.** `docs/security/AGENT_EXECUTION.md` recoge los requisitos y las opciones
A, B y C.

**Opción B, PR #136.** El usuario eligió B, y está implementada en un servicio aislado; los
detalles están en ADR-0051 y `docs/security/AGENT_EXECUTOR.md`:

- **Comunicación:** socket Unix con comprobación del uid llamante (`SO_PEERCRED`).
- **Por ejecución:** Landlock, aislamiento de señales y operaciones tipadas.
- **Arranque:** atestación que incluye una sonda real de Landlock.
- **Validación:**
  - suite completa: 1447 pasados;
  - contenedores reales: 6 de 6 comprobaciones de la atestación en verde y todos los intentos
    de escape denegados;
  - Docker Desktop del usuario: Landlock ABI 7 (comprobado el 2026-12-07).

## 8. M4: Rust Core

**Estado actual.** Hay tres crates:

- `nexaro-router`: port del router con las mismas reglas, en modo sombra o verificación.
- `nexaro-breaker`: adaptador opcional `rust_breaker.py`.
- `nexaro-contracts`.

La CI ejecuta fmt, clippy y los tests.

**Lo que no se ha hecho.** No se ha ampliado. Que Rust pase a decidir en producción requiere
autorización expresa, según una restricción vigente.

## 9. M5: framework de agentes

**Estado actual.** Hay perfiles de agente en `products/personal_ai`, sin ejecución real de
herramientas.

**Bloqueo.** Un orquestador con herramientas depende de M3 completo, es decir, del sandbox.
Construirlo ahora dejaría código sin poder habilitar.

## 10. M6: gestor de contexto

**Estado actual.** Ya existe ventana de historial estable (`history.stable_window_start`,
`HISTORY_LIMIT`), con presupuesto de caracteres. El router envía siempre el historial completo
de la ventana al modelo elegido.

**Lo que no se ha hecho.** No hay trabajo nuevo en esta tanda.

## 11. M7: plataforma de desarrollo

**Pendiente.** Sin código.

Las herramientas de desarrollo previstas (tests, git, build) son acciones de M3/M5 y heredan su
bloqueo.

## 12. M8: observabilidad

**Estado actual.** Hay:

- métricas de peticiones en memoria, con percentiles;
- logs JSON;
- `request_id`;
- panel de Operaciones;
- uso por modelo.

**Lo que falta.** No hay métricas del runtime de agentes, porque no hay ejecuciones. Los
eventos de auditoría de M1 y M2 sí quedan registrados en la tabla de auditoría.

## 13. M9: release candidate

**No alcanzable todavía.** Requiere:

- fusionar #132-#134, con tu autorización;
- la decisión del sandbox;
- desplegar la migración 23.

## 14. Estado de funcionalidades

| Funcionalidad | Estado | Evidencia |
|---|---|---|
| Workspace aislado por proyecto (R1) | Implementada y probada | #132; 52 tests; CI verde |
| API de workspace (6 rutas) | Implementada y probada | #132; inventario de aislamiento |
| Borrado del workspace al borrar el proyecto | Pendiente | NEEDS_HUMAN: política (sección 15) |
| Workspaces en el backup | Pendiente | El script solo copia la BD |
| Aprobaciones en servidor (R2) | Implementada y probada | #133; 36 tests; CI verde; SQLite y PostgreSQL |
| Interfaz de aprobaciones | Pendiente | Solo API |
| Ejecución acotada (R3) | Implementada y probada | #134; 26 tests |
| Sandbox de privilegios, red y FS (opción B) | Implementada y probada | #136; contenedores reales; Landlock ABI 7 en el Docker Desktop del usuario |
| Ejecución `python.run` / `python.unittest` | Implementada y probada | #136; desactivada por defecto; aprobación por operación |
| Otras herramientas mutadoras (git, build, red) | Pendiente | Sin operación tipada todavía |
| Consumo de aprobaciones por herramientas | Implementada y probada | #136 |
| Rust como decisor en producción | Bloqueada | Requiere autorización expresa |
| Router Rust en sombra o verificación | Implementada y probada | `main`; fuzz diferencial en CI |
| Orquestador de agentes con herramientas (M5) | Pendiente | Ya no está bloqueado: hay sandbox (#136) |
| Ventana de contexto estable (M6) | Implementada y probada | `main` (anterior a APEX) |
| Plataforma de desarrollo (M7): workspace y ejecución desde la interfaz | Implementada y probada | Tarjeta «Workspace» del proyecto; e2e con ejecutor real |
| Plataforma de desarrollo (M7): git, build y otras herramientas | Pendiente | Sin operación tipada todavía |
| Métricas de peticiones y logs (M8) | Implementada parcialmente | `main`; sin métricas de agentes |
| Release candidate (M9) | Pendiente | Ver sección 13 |

## 15. Riesgos y decisiones pendientes (NEEDS_HUMAN)

1. **Sandbox (M3). DECIDIDO: opción B** (2026-12-06, PR #136). Estas eran las opciones:
   - **A.** Contenedor efímero lanzado por el backend. Requiere el socket de Docker, que
     equivale a root en el host. **No recomendado**.
   - **B.** Servicio ejecutor separado en compose, sin red y con uid propio.
   - **C.** gVisor o bubblewrap dentro de ese servicio.

   Recomendación: **B**, que no da al backend control del host, y C como refuerzo si el coste
   en CPU del T480 lo permite (VERIFY).
2. **Borrado de workspaces** al borrar un proyecto. Opciones: inmediato, papelera con plazo
   o manual.
3. **Backups.** Los workspaces no entran en el backup. Hay que decidir si incluirlos.
4. **Migración 23.** Desplegar #133 cambia el esquema de la base persistente. El arranque hace
   una copia automática previa; se recomienda además la manual.
5. **Numeración de migraciones.** Lo que se porte de #93 tendrá que renumerarse (24 en
   adelante).
6. **Fusión de las PR.** Autorizada el 2026-12-07; hecha en el orden acordado.
7. **Workspaces (decidido el 2026-12-07).** Al borrar un proyecto no se borra su workspace, y
   los workspaces entran en los backups (PR aparte).

## 16. Verificación

**Ya observado.**

- **Suites completas locales**, cada una desde su rama:

  | Rama | Resultado |
  |---|---|
  | M1 (#132) | 1329 o más pasados, 0 fallos |
  | M2 (#133) | 1314 pasados, 22 omitidos |
  | M3 (#134) | 1303 pasados, 22 omitidos |

  Los omitidos dependen de Docker.
- **Calidad.** Ruff y `mypy packages products apps` limpios.
- **CI de GitHub.** #132 en verde en `93f5f80`. #133 en verde en `3051400`, tanto en el
  evento push como en pull_request.

**Pendiente de comprobar por ti** antes de autorizar una fusión: los checks de cada PR en
GitHub. Las pruebas de M3 son solo POSIX; en Windows, fuera de Docker, aparecen como
`skipped`. Su validación real es la CI de Linux.

Para ver el estado de los checks desde PowerShell 7, en la carpeta del repo:

```powershell
gh pr checks 134 -R Marbi8891/NEXARO-PERSONAL-AI-
```

Resultado esperado: todos los checks en `pass`.
