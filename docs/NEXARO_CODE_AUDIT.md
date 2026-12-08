# NEXARO CODE — integración en la rama operativa

Fecha: 2026-12-08. Base: `feature/tailscale-private-network`.

## Alcance

NEXARO CODE es un workbench web integrado en la aplicación actual. Mantiene HTML, CSS y JavaScript ES Modules, sin migrar a React ni introducir Electron.

- Selector de proyectos y acceso al workspace aislado de Agent Runtime.
- Explorador de directorios y lectura de archivos UTF-8.
- Editor propio basado en textarea, sin dependencias CDN.
- Workspace Broker y Patch Engine supervisado.
- Propuestas PatchSet con diff, hash SHA-256, aprobación explícita y aplicación atómica.
- Auditoría de propuesta, aprobación y aplicación.
- Aplicar un PatchSet modifica archivos, pero no ejecuta código.

## Límites de seguridad

- El cliente no proporciona rutas absolutas ni rutas del filesystem del host.
- El backend comprueba la propiedad del proyecto y del workspace.
- El Patch Engine valida rutas, symlinks, hashes base, tamaños y archivos protegidos.
- La aprobación queda vinculada al hash exacto del PatchSet.
- No se habilita terminal, shell, instalación de dependencias, Git commit/push, deploy ni acceso al Docker socket.
- La ejecución sigue separada y bajo Agent Runtime y su sandbox.

## Migraciones

La base operativa ya utiliza la versión 24 para Control Center. Por tanto, Patch Engine ocupa las versiones 25–27:

- 0025: tablas de workspaces y PatchSets.
- 0026: restricciones de inmutabilidad, propiedad y rutas no solapadas.
- 0027: serialización de aplicaciones por workspace.

Las migraciones SQLite y PostgreSQL conservan la misma secuencia. No se modifica ninguna migración aplicada.

## Validación pendiente

La integración se prepara en una rama separada. Antes de desplegar hay que ejecutar pytest, Ruff, Mypy, pruebas de integración, pruebas de frontend y E2E en el entorno local. No se declara CI ni ejecución local superados por el mero hecho de crear esta rama.
