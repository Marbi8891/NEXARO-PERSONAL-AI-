# ADR-0051: Ejecución de agentes en un servicio aislado (opción B)

- **Estado:** Aceptada por el usuario (2026-12-06, «Vamos con la opción B»). La PR está
  pendiente de revisión.
- **Fecha:** 2026-12-06
- **Relacionado:**
  - Hallazgo R3 de la revisión de la PR #93 (PR #130).
  - ADR-0050 (aprobaciones).
  - `docs/security/AGENT_EXECUTION.md` (opciones A, B y C).
  - `docs/security/AGENT_EXECUTOR.md` (modelo de amenazas y pruebas).

## Contexto

`run_bounded` (#134) limita recursos, pero no aísla privilegios: un proceso lanzado desde el
backend comparte su usuario, su red y el volumen `/data`, donde está la base de datos. El prompt
APEX exige mantener desactivadas las herramientas mutadoras mientras no haya un sandbox
demostrado.

## Opciones

| | Opción | Problema |
|---|---|---|
| A | Contenedor efímero lanzado por el backend | El backend necesita el socket de Docker: equivale a ser root en el host |
| **B** | **Servicio `executor` en compose: sin red, uid propio, sin `/data`** | Todos los workspaces están en el mismo volumen; hay que aislarlos por ejecución |
| C | B + gVisor o bubblewrap | bubblewrap necesita user namespaces, que el seccomp por defecto de Docker bloquea; gVisor cuesta CPU en el T480 |

## Decisión

**B**, con Landlock por ejecución para cubrir el problema de la opción B.

- **Contenedor `executor`** (perfil `agents`):
  - `network_mode: none`;
  - uid 10002, con el grupo 10001 compartido con el backend;
  - raíz de solo lectura, `cap_drop: ALL` y `no-new-privileges`;
  - `pids_limit` y `mem_limit` propios.

  Solo monta dos volúmenes: `nexaro_workspaces` y `nexaro_executor` (el del socket).
- **Comunicación con el backend:** socket Unix en ese volumen compartido. Sin puertos ni red, y
  sin secretos nuevos. El ejecutor solo acepta conexiones del uid del backend, comprobado con
  `SO_PEERCRED`.
- **Cada ejecución** pasa por `run_bounded`:
  - **Landlock:** puede escribir solo en su workspace y leer solo el sistema; no ve `/proc`,
    `/app`, los otros workspaces ni `/tmp`. Con la ABI 6 o superior, tampoco puede enviar
    señales al ejecutor.
  - **Límites:** rlimits, plazo con kill del grupo de procesos y salida acotada.
  - **Entorno:** limpio y con `umask 007`.
- **Sin comandos libres.** El backend traduce una operación tipada (`python.run`,
  `python.unittest`) a `argv`. El ejecutor solo admite programas de una lista cerrada
  (`python3`).
- **Aprobación.** Cada ejecución consume una aprobación de M2 para exactamente esa operación.
- **Atestación.** Al arrancar, el ejecutor comprueba su propio sandbox, incluida una sonda real
  de Landlock. Si alguna comprobación falla, rechaza todas las ejecuciones; no hay modo
  degradado.
- **Desactivada por defecto.** Para activarla hacen falta `AGENT_EXECUTION_ENABLED=true` y el
  perfil `agents`.

## Consecuencias

- **Permisos de los workspaces (M1).** Pasan a 0770 y 0660, con la raíz a 0710, para que el
  ejecutor pueda trabajar a través del grupo.
- **Ubicación.** Los workspaces se mueven a su propio volumen (`/workspaces`) y salen de
  `/data`.
- **Requisito de kernel.** Docker Desktop (WSL2) tiene que ofrecer Landlock; si no lo ofreciera,
  la atestación fallaría y no se ejecutaría nada. Comprobado el 2026-12-07 en el equipo del
  usuario: ABI 7.
- **Riesgos que quedan:**
  - Un trabajo puede llenar el disco del volumen de workspaces: la cuota de M1 solo se aplica a
    las escrituras por la API.
  - Un trabajo puede conectarse al socket del ejecutor, aunque se le rechaza por uid.
  - Mientras dura un trabajo, el ejecutor no atiende nada más: va de uno en uno.
