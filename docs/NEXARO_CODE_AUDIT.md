# NEXARO CODE — auditoría de punto de partida

Fecha de revisión: 2026-12-08. Rama base: `main`.

## Decisiones de producto confirmadas

- NEXARO CODE se integra en la aplicación web de NEXARO.
- La experiencia visual será propia de NEXARO; no se migrará el frontend a React.
- El editor y las operaciones tendrán autonomía controlada.
- La primera entrega utiliza el workspace aislado ya presente en Agent Runtime.

## Estado comprobado en GitHub

| Componente | Evidencia | Estado en main |
|---|---|---|
| Frontend | `frontend/js`, vistas ES Modules y CSS existente | Disponible |
| Proyectos | `/api/projects` y propiedad por usuario | Disponible |
| Workspace de proyecto | `products/agent_runtime/workspaces.py` y `routers/agent_workspaces.py` | Disponible; lectura y escritura directas en API |
| Aprobaciones y ejecución | `agent_approvals.py`, `agent_executions.py`, ejecutor aislado | Disponible; operaciones tipadas y sandbox separado |
| Workspace Broker + Patch Engine | PR #83, rama `feat/patch-engine-backend` | PR abierta en borrador; no integrada en main |
| IDE y conexión a backend | PR #92, rama `feat/ide-patch-engine-integration-final` | PR abierta en borrador; su cliente Electron no coincide con la decisión de IDE web integrado |
| Agent Runtime verificado | PR #93, rama `security/agent-runtime-audit` | PR abierta en borrador; no integrada en main |
| UI de workspace y ejecución | PR #139, rama `feat/agent-runtime-ui` | PR abierta en borrador; no integrada en main |

## Dependencias y riesgos

1. No habilitar edición directa desde NEXARO CODE usando el endpoint actual `PUT /api/projects/{id}/workspace/file`: no implementa la aprobación de un PatchSet.
2. No habilitar terminal, ejecución libre, instalación de dependencias, Git commit/push ni deploy desde el Workbench.
3. La edición asistida debe generar PatchSets y usar el backend para validar hash, identidad, propiedad y aprobación explícita.
4. Antes de integrar PR #83 hay que resolver sus dependencias declaradas y revisar las migraciones 0026–0028. No basta con que GitHub marque la PR como mergeable.
5. PR #92 está orientada a Electron. Reutilizar su lógica de autenticación, contexto y Patch Engine donde proceda, pero no adoptar Electron como shell del producto web.
6. PR #93 y #139 deben revisarse por separado y no fusionarse automáticamente.

## Alcance implementado en esta rama

- Nueva ruta integrada `#/code` y acceso desde la navegación principal.
- Selector de proyectos y provisión del workspace mediante endpoints existentes.
- Explorador de directorios, migas de pan, lectura de archivos UTF-8 y vista monoespaciada.
- La vista es explícitamente de solo lectura. No llama al endpoint de escritura ni a endpoints de ejecución.
- Se reutiliza el aislamiento y control de propiedad existente del Agent Runtime.

## Siguiente trabajo

- Auditar dependencias y CI de PR #83, #92, #93 y #139.
- Consolidar Patch Engine y contratos de aprobación en una base integrable.
- Añadir CodeMirror 6 como dependencia empaquetada y mantener la interfaz visual propia; no cargar scripts desde CDN porque la CSP de NEXARO es same-origin.
- Conectar el chat contextual a selección de proyecto/archivos, filtrando secretos y limitando el contexto.
- Mostrar diff de PatchSet y exigir aprobación humana antes de aplicar cambios.
- Añadir pruebas unitarias, integración, seguridad y E2E para propiedad, rutas, symlinks, archivos grandes, cancelación y ausencia de escrituras sin aprobación.

## Limitación de esta auditoría

La revisión se hizo sobre metadatos y archivos consultables en GitHub. No se ejecutó el repositorio ni Docker en el equipo local; por tanto, esta rama no declara pruebas locales ni CI superado.
