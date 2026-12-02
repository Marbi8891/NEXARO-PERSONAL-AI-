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

La migración 0027 añade restricciones en SQLite y PostgreSQL, incluyendo una clave de ruta canónica y un bloqueo transaccional para registrar workspaces sin solapamientos, además de:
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

La resolución de rutas utiliza comprobaciones de symlinks y apertura del archivo final con O_NOFOLLOW, pero parte de las operaciones de directorio sigue usando rutas Path. Esto reduce los ataques por symlink estático, pero no constituye una defensa completa frente a carreras concurrentes sobre directorios padre. Antes de habilitar este flujo en un entorno multiusuario o expuesto a procesos no confiables, la aplicación y recuperación deben migrar a operaciones basadas en descriptores de directorio (openat/dir_fd) y probar carreras de symlink, sustitución de directorios y escrituras concurrentes.

La ejecución de código hostil requiere una revisión independiente del aislamiento del Sandbox Runner. Este ADR no la habilita.
