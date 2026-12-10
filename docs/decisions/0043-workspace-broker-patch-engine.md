# ADR-0043: Workspace Broker y Patch Engine supervisado

- **Estado:** Implementación en revisión; no integrar hasta completar CI y revisión de seguridad.
- **Fecha:** 2026-12-02
- **Relacionada con:** ADR-0036 (Software Factory), ADR-0041 (Code Validation Engine), ADR-0042 (AI Engineering).

## Contexto

NEXARO IDE necesita que el backend aplique el código propuesto por el Core sin que el usuario tenga que copiarlo al workspace. El modelo no debe escribir en el filesystem ni ejecutar comandos directamente.

## Decisión

El backend expone un Workspace Broker y un Patch Engine. Los agentes generan propuestas estructuradas; el backend valida y presenta el diff; el usuario aprueba un hash concreto; el backend aplica ese PatchSet al workspace autorizado.

El workspace root se configura mediante NEXARO_WORKSPACE_ROOT y, en Docker Compose, se monta como volumen separado en /workspaces. No se acepta una ruta absoluta del host en las peticiones. Cada workspace se registra con propietario y ruta relativa ASCII, y todas las consultas se filtran por el usuario autenticado. No se permiten workspaces solapados: ni un workspace dentro de otro ni un padre que contenga uno ya registrado.

## Contrato de PatchSet

Cada propuesta incluye:

- versión de esquema, workspace, propietario, tarea y resumen;
- operaciones add, modify y delete;
- ruta relativa, justificación por archivo, contenido UTF-8 y hash del contenido;
- hash base esperado para modify y delete.

Límites actuales: 50 operaciones, 256 KB por archivo, 1 MB de contenido total y 1,5 MB para el JSON serializado. Las propuestas caducan a las 24 horas.

## Validación de rutas y contenido

El backend rechaza rutas absolutas, traversal, separadores Windows, componentes vacíos, puntos y nombres reservados, rutas no NFC, caracteres de control, symlinks detectados, rutas repetidas sin distinguir mayúsculas y archivos fuera del workspace.

Se bloquean .git, .nexaro, .env*, .aws, .azure, .gnupg, .docker, .kube, .terraform, .config, archivos .netrc/.pypirc/.git-credentials, credenciales, claves privadas, bases de datos, estados de Terraform, workflows y acciones CI, Docker/Compose y manifiestos de dependencias. Los archivos deben ser UTF-8 y se limita el tamaño antes de leerlos.

Los hashes base se comparan al crear la propuesta y otra vez al aplicar. Si el archivo cambió después de la aprobación, el backend marca el PatchSet como conflicto y no sobrescribe el cambio.

## Aprobación y persistencia

El SHA-256 canónico cubre propietario, workspace, tarea, resumen, rutas, operaciones, hashes base y contenido. El usuario debe aprobar ese hash exacto. La aprobación caduca y no se puede reutilizar para un contenido distinto.

La migración 0025 añade restricciones en SQLite y PostgreSQL, incluyendo una clave de ruta canónica y un bloqueo transaccional para registrar workspaces sin solapamientos, además de:
- mantener inmutables el contenido, el hash, la identidad y la fecha de creación del PatchSet;
- permitir únicamente las transiciones de estado previstas;
- exigir hash y fecha de aprobación para pasar a approved;
- impedir insertar propuestas directamente en estados posteriores;
- impedir cambiar la propiedad o la ruta registrada de un workspace.

## Aplicación y recuperación

El backend crea una copia de recuperación fuera del workspace, escribe cada archivo mediante un temporal en el mismo directorio y reemplazo atómico, preserva permisos y verifica el hash final. Si una operación falla, restaura los archivos previos. Si el proceso se interrumpe en estado applying, el arranque intenta restaurar el snapshot antes de servir peticiones.

Los snapshots se eliminan después de una aplicación o recuperación correctas. No son un sistema de versiones permanente.

## Límites deliberados

- Aplicar un PatchSet no ejecuta el código ni instala dependencias.
- No se conceden shell, Docker socket, red, Git commit/push, merge ni despliegue.
- Code Validation sigue siendo un subsistema separado. No se conecta automáticamente al Patch Engine.
- La aprobación autoriza solo el hash revisado, no futuras propuestas ni comandos.
- El backend sigue siendo la única capa que escribe en el workspace.

## Riesgos pendientes antes de integrar

La validación de propuestas, lectura de contenido, generación de diff, listado, snapshots, aplicación, borrado y recuperación usan descriptores de directorio y operaciones relativas (openat/dir_fd), con O_NOFOLLOW en cada componente y stat sin seguir symlinks. Las escrituras usan un temporal exclusivo en el directorio ya abierto, fsync y replace relativo al mismo descriptor. Las operaciones add crean el destino con semántica exclusiva para no sobrescribir un archivo que aparezca concurrentemente. El rollback de un add solo elimina el archivo si su contenido coincide con el hash propuesto, para no borrar un archivo externo que haya ganado la carrera. Una migración añade un índice único parcial que permite una sola aplicación activa por workspace; el servicio también comprueba que la transición a applying haya afectado exactamente a una fila. Una copia de recuperación preexistente nunca se borra al iniciar otra petición: el PatchSet falla con conflicto y requiere inspección, para evitar que una segunda petición elimine el snapshot que otra está preparando. Si queda una copia huérfana tras una interrupción anterior a la transición a applying, la limpieza es manual y supervisada. El acceso por descriptor impide que un symlink estático redirija la operación, pero no sustituye el aislamiento del workspace frente a procesos con permisos para renombrar directorios. Antes de habilitarlo en un entorno con procesos no confiables, hay que probar carreras de symlink, renombrado de directorios y escrituras externas concurrentes.

La ejecución de código hostil requiere una revisión independiente del aislamiento del Sandbox Runner. Este ADR no la habilita.


## Addendum: integración con Agent Runtime (2026-12-08)

La integración web no acepta `relative_path` enviado por el cliente. Cuando el workspace se
asocia a un proyecto, la API comprueba su propiedad y registra la ruta determinista que ya usa
Agent Runtime (`workspace_key(owner_user_id, project_id)`) después de provisionar ese workspace
mediante su API interna. Así, la vista de archivos del IDE y Patch Engine operan sobre el mismo
directorio aislado y no crean dos copias del proyecto. Los workspaces sin proyecto conservan una
ruta UUID generada por el servidor.

En la rama de integración sobre el `main` actual, las migraciones Patch Engine ocupan las
versiones 24–27, después de `0023_agent_approvals`. No se importan las migraciones antiguas
0023–0025 de Code Validation y pairing de escritorio: esas ramas no forman parte de `main` y
tienen numeración incompatible con la línea actual. La migración 24 crea workspaces y PatchSets;
la 25 añade las restricciones de inmutabilidad y rutas no solapadas; la 26 serializa las
aplicaciones por workspace; la 27 impide reasignar manualmente `project_id` y solo permite su
desvinculación cuando se elimina el proyecto.

El Patch Engine no hereda las autorizaciones de ejecución. Aplicar un PatchSet modifica archivos,
pero no ejecuta código. Las operaciones de ejecución siguen bajo Agent Runtime y requieren su
propia aprobación y sandbox.
