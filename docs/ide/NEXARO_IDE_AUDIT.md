# NEXARO IDE — Auditoría inicial del repositorio

- Fecha de revisión: 2026-12-02
- Repositorio: `Marbi8891/NEXARO-PERSONAL-AI-`
- Rama principal: `main`
- Base observada: `efe7cf9785f9af3f09c34bb2e62f586ca4e7f369`
- Método: lectura de documentación y archivos de GitHub, comparación de ramas y revisión de metadata/PRs.
- Limitación: no se ha clonado ni ejecutado el repositorio en el equipo Windows del propietario. Los resultados de CI descritos proceden de la auditoría previa de 2026-12-01; no se han vuelto a ejecutar en esta revisión.

## 1. Resumen ejecutivo

NEXARO AI dispone de una base aprovechable para un IDE agéntico: FastAPI modular, frontend ES Modules, AI Gateway, Router, autenticación, permisos, auditoría, proyectos, documentos, Docker y herramientas de validación en desarrollo.

No se ha encontrado una aplicación desktop documentada ni un workbench de código en la arquitectura principal. El frontend actual es una aplicación web servida por FastAPI. No hay evidencia en la estructura documentada de Electron, CodeMirror, terminal integrada, LSP, DAP o gestor Git de IDE.

La Fábrica existente en `main` (ADR-0036) gestiona encargos: brief, requisitos, desglose de trabajo, presupuesto y propuesta. No implementa aplicaciones ni agentes de código.

La recomendación es crear NEXARO IDE como cliente desktop separado y reutilizar el Core existente. No reconstruir NEXARO AI ni convertir la aplicación en microservicios.

## 2. Componentes reutilizables

| Componente | Evidencia | Decisión |
|---|---|---|
| Backend FastAPI | `apps/api/nexaro_api` | Reutilizar |
| Arquitectura modular | `ARCHITECTURE.md`, test de dependencias | Mantener |
| AI Gateway | `packages/ai_gateway` | Reutilizar como único acceso a modelos |
| AI Router | `packages/ai_gateway/router.py` | Reutilizar y ampliar por tareas |
| Ollama y proveedores cloud | Documentados en README/API | Reutilizar respetando política de nube |
| Identidad y permisos | `nexaro_core.identity/organizations` | Reutilizar; revisar modelo de sesión local |
| Auditoría | `nexaro_core.audit` | Reutilizar para operaciones del Core |
| Proyectos e instrucciones | API de proyectos y contexto | Ampliar sin duplicar |
| Documentos y BM25 | API de documentos | Reutilizar como fuente opcional |
| Métricas de uso | `model_usage` y observabilidad | Reutilizar |
| Docker Compose | `compose.yaml` | Reutilizar para desarrollo; no acoplar el IDE al socket |
| Fábrica de encargos | ADR-0036 | Mantener separada del flujo de coding |
| SECOND BRAIN | Integración/conocimiento existente en el ecosistema | Integrar mediante adaptador y permisos |

## 3. Ausencias para el IDE

No se ha encontrado evidencia en la arquitectura de `main` de:
- Aplicación Electron o instalador Windows.
- Editor de código con gestión de pestañas y buffers.
- Workspace broker para acceso acotado al filesystem local.
- Terminal/PTY integrada.
- Gestor Git interactivo.
- Cliente LSP o DAP.
- Sistema de patches con aprobación desde el editor.
- Orquestador de tareas de desarrollo de extremo a extremo.
- Registro de ejecuciones de agentes con gates humanos.

Estas son ausencias respecto a la documentación y archivos revisados; requieren confirmación en una inspección local completa antes de afirmar que no existe ningún prototipo aislado.

## 4. Ramas y trabajos relacionados

Comparaciones realizadas respecto a `main`:

| Rama | Comparación | Lectura |
|---|---|---|
| `feat/software-factory` | 0 commits ahead / 25 behind | Rama antigua; no usar como base |
| `feature/real-coding-agent` | 14 ahead / 211 behind; divergida | Prototipo separado `agent-hub`; no integrar directamente |
| `feat/agent-runtime-foundation` | 31 ahead / 117 behind; divergida | Base antigua de agentes; rescatar solo ideas/código tras revisión |
| `feature/code-validation-sandbox` | 10 ahead / 0 behind | Trabajo de validación/sandbox pendiente de integrar |
| `feature/code-validation-self-correction-loop` | 12 ahead / 0 behind | Extiende validación con bucle de corrección; revisar cadena PR antes de integrar |

PRs relevantes observados como abiertos en la búsqueda:
- #61: runner/sandbox.
- #62: bucle de autocorrección.
- #63: API, persistencia y métricas.
- #64: evaluación con modelo real y contexto.
- #65: auditoría técnica.
- #66: borrado de validaciones completadas.
- #67: C1 Academy; no forma parte del IDE.

La auditoría previa del 1-12-2026 describe la cadena #60 → #61 → #62 → #63 → #64 y advierte que no debe integrarse fuera de orden. El estado de checks de cada PR debe volver a consultarse antes de cualquier integración.

## 5. Hallazgos técnicos y riesgos

### IDE-AUD-001 — No existe todavía una capa desktop integrada
**Prioridad: P0**

El frontend principal es HTML/CSS/ES Modules servido por FastAPI. No se debe convertirlo sin más en una aplicación desktop con privilegios Node. Crear un shell Electron independiente y mantener el renderer sin acceso directo al sistema operativo.

### IDE-AUD-002 — No hay broker de workspace
**Prioridad: P0**

El Core actual no debe recibir acceso general al disco del host. El IDE necesita un broker local que restrinja las operaciones a workspaces autorizados, valide rutas y presente patches antes de escribir.

### IDE-AUD-003 — La Fábrica actual no es un coding agent
**Prioridad: P0**

ADR-0036 cubre gestión comercial de encargos. El IDE requiere un dominio separado de tareas de ingeniería, ejecuciones, patches, revisiones y aprobaciones. No reutilizar las tablas de encargos como gestor de desarrollo.

### IDE-AUD-004 — Riesgo en el Docker Socket Proxy
**Prioridad: P0 para habilitar ejecución agéntica**

La auditoría del 1-12-2026 encontró que `CONTAINERS=1` permite una superficie amplia de API y el proxy no valida el cuerpo de creación del contenedor. La especificación fija del runner protege el camino esperado, pero un runner comprometido podría intentar pedir un contenedor peligroso.

Acción: diseñar broker con allowlist y validación del cuerpo, o daemon aislado/rootless. No activar ejecución de agentes en un despliegue expuesto hasta cerrar o aceptar formalmente el riesgo y repetir pruebas.

### IDE-AUD-005 — Prototipo coding agent divergido
**Prioridad: P1**

`feature/real-coding-agent` está 14 commits por delante y 211 por detrás de main. Añade un servicio `agent-hub` independiente. La auditoría anterior señala autenticación insuficiente en una versión histórica y que ejecutar Python/Node/pip/npm/make equivale a ejecución arbitraria. Tratarlo como referencia, no como base de integración.

### IDE-AUD-006 — Documentación de estado inconsistente
**Prioridad: P1**

README, `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md` y `API.md` reflejan recuentos/versiones de migraciones diferentes. Por ejemplo, README presenta un estado anterior mientras la arquitectura/API describen módulos posteriores. Antes de usar estos documentos como fuente única de verdad, reconciliar estado y fechas. Los endpoints descritos en API deben contrastarse con el código y CI.

### IDE-AUD-007 — Rendimiento y presupuesto de modelos
**Prioridad: P1**

La auditoría del Code Validation Engine advierte que el hardware objetivo puede ser CPU-only y que varios agentes o correcciones multiplican la latencia. El MVP debe usar llamadas secuenciales, tareas opt-in, límites de contexto y presupuestos configurables.

### IDE-AUD-008 — Persistencia y retención de artefactos
**Prioridad: P1**

La auditoría previa encontró que resultados de validación sin conversación podían persistir sin política de retención. PR #66 aborda borrado individual de trabajos completados, pero no sustituye una política general de retención. Definir retención, borrado y exportación para patches, logs y contexto de proyecto.

## 6. Decisiones recomendadas

1. Electron como shell desktop, HTML/CSS/ES Modules en renderer.
2. CodeMirror 6 como motor de texto, con experiencia visual propia.
3. xterm.js para visualización de terminal; ejecución gestionada por broker.
4. NEXARO AI Core como backend de IA y orquestación, sin duplicar Gateway.
5. Workspace Broker local y explícitamente autorizado.
6. Agentes devuelven patches; no escriben directamente en el host.
7. Sandbox separado con revisión de seguridad antes de activar ejecución no confiable.
8. Git CLI como fuente de verdad.
9. LSP/DAP después del MVP.
10. Aprobación humana antes de merge, release o despliegue.

## 7. Próximas verificaciones

- Descargar y ejecutar CI sobre el SHA actual de main y la cadena #61–#64.
- Revisar patches y comentarios de seguridad de #61–#66.
- Verificar la configuración real de Docker Desktop en Windows.
- Medir Ollama real en el ThinkPad y el Mac, si siguen siendo entornos objetivo.
- Inspeccionar localmente los directorios no documentados antes de cerrar el inventario.
- Crear prototipo Electron + CodeMirror sin privilegios y probar acceso al workspace.
- Confirmar empaquetado y ciclo de vida de FastAPI como sidecar.

## 8. Limitaciones

Esta auditoría no es una auditoría de penetración ni una ejecución local del producto. No se ha clonado el repositorio, ejecutado pytest, construido imágenes Docker, instalado Electron ni medido rendimiento en el equipo del propietario. Los datos de CI y pruebas del sandbox se citan como resultados de la auditoría previa, no como pruebas repetidas el 2-12-2026.
