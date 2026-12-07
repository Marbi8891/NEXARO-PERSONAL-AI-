# Workspaces de proyecto del runtime de agentes (APEX M1)

Estado: **implementado y probado** para provisión y operaciones de archivos hechas por el propio usuario a través de la API. **No hay ejecución de herramientas ni de procesos sobre el workspace**: eso queda bloqueado hasta tener aprobaciones en el servidor (M2) y un sandbox verificado (M3).

Esto corrige el hallazgo **R1** de `docs/security/AGENT_RUNTIME_RECONCILIATION_REVIEW.md`, que describía un workspace común entre usuarios en la PR #93.

## Modelo de amenaza

Un usuario autenticado intenta:

- leer, escribir, listar o borrar en el workspace de otro usuario;
- hacer lo mismo en otro proyecto suyo;
- salir del directorio autorizado con identificadores o rutas manipulados: `..`, rutas absolutas, `\`, NUL, caracteres de control o rutas codificadas en la URL;
- usar enlaces simbólicos plantados dentro de su workspace para leer o escribir fuera;
- agotar el disco.

## Defensas (código: `products/agent_runtime/workspaces.py`, API: `apps/api/nexaro_api/routers/agent_workspaces.py`)

| Defensa | Cómo |
|---|---|
| Identidad | Cada ruta exige sesión (`CurrentUser`). Las mutaciones validan además el `Origin`. |
| Propiedad | Antes de tocar el disco, `projects.get_project(user_id, project_id)` comprueba en la base de datos que el proyecto es del usuario. Un proyecto ajeno o inexistente responde lo mismo: 404. |
| Directorio opaco | `sha256(propietario \0 proyecto)` bajo `AGENT_WORKSPACE_ROOT`. Ningún identificador externo forma parte de la ruta. |
| Rutas de archivo | `split_path` solo admite nombres corrientes separados por `/`. Rechaza rutas absolutas, `.`, `..`, componentes vacíos, `\`, NUL y caracteres de control, más de 16 niveles, nombres de más de 255 bytes y el prefijo temporal interno. |
| Enlaces simbólicos | Cada operación recorre la ruta desde un descriptor del workspace con `O_NOFOLLOW` y `dir_fd`. Un enlace en cualquier componente da 400; nunca se sigue.<br>Al listar, un enlace aparece como `other`, sin tamaño.<br>Escribir sobre un enlace reemplaza el enlace, no su destino; borrarlo borra solo el enlace.<br>No se usa `Path.resolve()` sobre rutas del usuario. |
| Archivos especiales | Solo se leen archivos regulares (`O_NONBLOCK` + `fstat`): un FIFO no bloquea la petición. |
| Permisos | Directorios 0770, archivos 0660 y raíz 0710: el grupo puede atravesar la raíz, pero no listarla. Se aplican con `fchmod`, así que no dependen de la umask. En Docker, el grupo 10001 lo comparten el backend (10001) y el ejecutor (10002, `AGENT_EXECUTOR.md`). La raíz no puede ser un enlace, ni `/`, ni el home. |
| Escritura atómica | Archivo temporal con `O_CREAT\|O_EXCL\|O_NOFOLLOW` y `rename` relativo al descriptor. Si falla, no deja restos. |
| Límites | `AGENT_WORKSPACE_MAX_FILE_BYTES` (1 MiB), `AGENT_WORKSPACE_QUOTA_BYTES` (50 MiB) y `AGENT_WORKSPACE_MAX_ENTRIES` (2 000) por workspace. La lectura también está acotada aunque el archivo crezca mientras se lee. |
| Auditoría | `agent_workspace.provision`, `.write` y `.delete` con usuario, proyecto, IP, ruta y tamaño. **Nunca el contenido.** |
| Plataforma | Sin `O_NOFOLLOW`/`dir_fd` (Windows nativo) responde 503: no se degrada a un modo inseguro. El backend corre en Linux (Docker). |

## Pruebas

- `tests/unit/test_agent_workspaces.py` (35 pruebas), contra la capa de archivos:
  - identificadores maliciosos;
  - rutas peligrosas;
  - raíz enlazada;
  - aislamiento usuario/proyecto;
  - enlaces a archivos externos y a otro workspace (lectura, listado, escritura y borrado);
  - escritura y borrado sobre enlaces;
  - FIFO;
  - límites;
  - limpieza tras un fallo.
- `tests/integration/test_agent_workspace_api.py` (17 pruebas), contra la API real:
  - un segundo usuario recibe 404 en las 6 operaciones y el disco no cambia;
  - proyectos del mismo usuario aislados;
  - traversal, también codificado en la URL;
  - enlace plantado hacia el workspace de otro usuario y hacia fuera;
  - límites;
  - archivo binario;
  - `Origin` y sesión;
  - auditoría sin contenido.

## Lo que NO cubre (pendiente o fuera de alcance)

- **Ejecución.** Ningún agente ni herramienta opera aún sobre estos workspaces. Cuando lo hagan, el proceso tendrá que estar aislado (M3): este módulo protege las operaciones de la API, no un proceso arbitrario con acceso al sistema de archivos.
- **Separación por usuario del sistema operativo.** Todos los workspaces pertenecen al mismo usuario del contenedor (`nexaro`). El aislamiento es lógico: rutas opacas, propiedad comprobada y operaciones sin seguir enlaces. Nada impide que un proceso del propio backend lea otro workspace. La separación real de procesos es trabajo de M3.
- **Carreras con procesos concurrentes.** El recorrido por descriptores evita seguir un enlace aunque se cree entre la validación y el uso. Pero el cálculo de la cuota no es atómico respecto a escrituras simultáneas del mismo usuario, que pueden superarla ligeramente.
- **DECISIÓN (2026-12-07): al eliminar un proyecto no se borra nada.**
  - El workspace se conserva, aunque queda inaccesible por la API, porque la comprobación de
    propiedad falla.
  - Ningún código del backend borra workspaces enteros.
  - Si algún día se quiere liberar espacio, se hará a mano, con una copia previa.
- **DECISIÓN (2026-12-07): los workspaces entran en todas las copias.**
  - `scripts/backup_nexaro.ps1` guarda el volumen `nexaro_workspaces` en `workspaces.tar.gz`.
  - `verify_backup.ps1` lo comprueba.
  - `restore_nexaro.ps1` lo restaura sin borrar lo que hubiera: lo existente se mueve a
    `.replaced-<fecha>/`.

  Detalles en `BACKUP_RESTORE.md`.
