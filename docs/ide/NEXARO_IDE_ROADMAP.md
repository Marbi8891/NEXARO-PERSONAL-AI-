# NEXARO IDE — Hoja de ruta incremental

- Estado: propuesta v0.1
- Regla: cada fase termina con una demo funcional, pruebas y revisión humana.
- No se modifica `main` directamente.

## Fase 0 — Auditoría y decisiones (actual)

Objetivos:
- Auditar NEXARO AI y las ramas/PRs relevantes.
- Determinar qué módulos son reutilizables y cuáles son prototipos obsoletos.
- Cerrar requisitos y ADRs de Electron, editor, workspace broker y ejecución.
- Definir contratos y límites de seguridad.

Entregables:
- Requisitos, arquitectura, auditoría, roadmap y backlog.
- Inventario de dependencias y riesgos.
- ADRs pendientes y decisiones explícitas.

Gate:
- No se implementa ni activa ejecución de agentes hasta aprobar el diseño de permisos y sandbox.

## Fase 1 — Desktop shell y workbench

Alcance:
- Electron con seguridad por defecto.
- Ventana, menú, preferencias y sistema visual.
- Project Explorer para abrir carpetas.
- CodeMirror 6 con pestañas, guardar, búsqueda y dirty state.
- Terminal PowerShell visible.
- Gestión básica de sesiones.

Pruebas:
- Unit tests de IPC y rutas.
- E2E: abrir proyecto, abrir archivo, editar, guardar, cerrar y reabrir.
- Verificación de aislamiento del renderer.
- Pruebas de rutas traversal y symlinks.

Gate:
- El IDE debe funcionar sin NEXARO AI Core.

## Fase 2 — Herramientas de desarrollo

Alcance:
- Git status/diff/stage/commit/branch/log.
- Ejecución manual de tests y linters.
- Panel Problems/Output.
- Búsqueda global en workspace.
- Conexión de estado con FastAPI existente.
- Registro de errores de conexión.

Pruebas:
- Repositorio temporal de prueba.
- Cambios de Git reproducibles.
- Terminal no bloquea la UI.
- El backend no recibe rutas arbitrarias del host.

Gate:
- Aprobación de permisos de filesystem y procesos.

## Fase 3 — AI Assistant contextual

Alcance:
- Chat lateral con streaming.
- Contexto de proyecto, archivo y selección explícitos.
- Límites de contexto y exclusión de secretos.
- Propuestas de edición mediante patches.
- Diff, aceptar/rechazar y undo.
- Historial de conversaciones/tareas.

Pruebas:
- El asistente no modifica archivos antes de aprobación.
- El patch se rechaza si el archivo cambió desde su lectura.
- El contexto no incluye archivos fuera del workspace.
- El usuario puede cancelar generación y descartar cambios.

Gate:
- Revisión de privacidad y protección frente a prompt injection.

## Fase 4 — Software Factory supervisada

Alcance:
- Task Orchestrator y estados persistentes.
- Product Analyst, Architect, Planner, Developer, QA y Security Reviewer.
- Plan visible con aprobación.
- Developer produce patches, no escrituras directas.
- QA ejecuta tests deterministas y revisa de forma independiente.
- Informe de ejecución y límites de coste/reintentos.

Pruebas:
- Flujo completo con proyecto de ejemplo.
- Fallo de tests activa corrección limitada.
- Fallo de seguridad bloquea entrega.
- Cancelación y reinicio recuperan el estado.
- Ningún agente puede aprobar su propio trabajo.

Gate:
- Aprobación del modelo de permisos y ejecución aislada.

## Fase 5 — Sandbox y evaluación de código

Alcance:
- Resolver AUD-001 del Docker Socket Proxy.
- Integrar el runner validado.
- Imagen de ejecución fijada y reproducible.
- Límites y limpieza de contenedores.
- Evaluación con tests visibles y ocultos.
- Retención y borrado de artefactos de validación.

Pruebas:
- Tests de aislamiento, escape, red, secretos, recursos y cleanup.
- Pruebas reales en Windows/Docker Desktop.
- Evaluación con Ollama real en el hardware objetivo.
- Informe de latencia, coste y tasa de corrección.

Gate:
- No habilitar para tareas no confiables hasta superar revisión de seguridad.

## Fase 6 — IDE avanzado

Alcance:
- LSP para Python y TypeScript primero.
- DAP para depuración.
- Workspaces multi-repositorio.
- Plantillas y asistentes de creación de proyectos.
- Memory Center con SECOND BRAIN.
- Métricas y analítica de productividad.

Gate:
- Cada integración se añade solo si tiene pruebas y documentación.

## Fase 7 — Beta y distribución

Alcance:
- Empaquetado Windows.
- Instalador y actualizaciones firmadas cuando exista certificado.
- Logs locales con redacción.
- Migración y recuperación de preferencias.
- Pruebas de instalación limpia y actualización.
- Manual de usuario y guía de resolución de problemas.

Gate:
- Checklist de release, SBOM, escaneo de dependencias y pruebas E2E.

## Prioridad de implementación

1. Fase 0 y decisiones pendientes.
2. Fase 1: editor útil sin IA.
3. Fase 2: herramientas de desarrollo.
4. Fase 3: asistente que propone cambios seguros.
5. Fase 4: ejecución agéntica supervisada.
6. Fase 5: sandbox robusto y evaluación.
7. Fases 6 y 7.

No se desarrollarán todos los agentes al mismo tiempo. Primero se validará un único flujo: una tarea pequeña de Python, un patch, pytest, revisión independiente y aprobación humana.

## Política de cambios

- Cada fase en una rama propia.
- PR pequeño, con alcance declarado.
- CI obligatorio.
- No fusionar PRs apilados fuera de orden.
- No actualizar dependencias masivamente dentro de una funcionalidad.
- No cambiar migraciones ya aplicadas.
- No tocar producción ni datos persistentes sin aprobación.
