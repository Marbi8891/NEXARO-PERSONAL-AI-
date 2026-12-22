# NEXARO IDE — Requisitos de producto

- Estado: borrador para revisión
- Versión: 0.1
- Base de auditoría: `main` @ `efe7cf9785f9af3f09c34bb2e62f586ca4e7f369`
- Plataforma inicial: Windows 10/11
- Producto: aplicación de escritorio integrada con NEXARO AI

## 1. Objetivo

NEXARO IDE será un entorno de desarrollo de escritorio que combine edición de código, herramientas habituales de un IDE y una Software Factory multiagente. El usuario podrá programar manualmente, solicitar ayuda contextual o delegar una tarea de desarrollo completa.

La aplicación debe seguir siendo útil si NEXARO AI Core u Ollama no están disponibles. La edición local, el explorador, Git y la terminal no dependerán del servicio de IA.

## 2. Usuarios y modos de trabajo

Usuario inicial: propietario/desarrollador de NEXARO.

Modos de trabajo:
- **IDE:** el usuario controla la edición y ejecución; la IA ayuda bajo demanda.
- **Factory:** el usuario define un objetivo y los agentes preparan un plan, cambios, pruebas e informe.
- El usuario puede cambiar de modo sin cambiar de proyecto.

La ejecución autónoma requiere permisos explícitos. El sistema no fusionará cambios en `main`, no publicará versiones y no desplegará producción sin aprobación humana.

## 3. Alcance funcional

### P0 — MVP

| ID | Requisito | Criterio de aceptación |
|---|---|---|
| IDE-001 | Aplicación Windows instalable y arrancable | Inicio/cierre limpio; errores de arranque visibles |
| IDE-002 | Crear y abrir proyectos locales | Abrir una carpeta existente y crear un proyecto vacío |
| IDE-003 | Explorador de archivos | Árbol, crear/renombrar/eliminar con confirmación |
| IDE-004 | Editor de código personalizado | Pestañas, edición, guardado, dirty state, búsqueda en archivo |
| IDE-005 | Lenguajes iniciales | Python, JavaScript, TypeScript, HTML, CSS y JSON mediante extensiones de editor |
| IDE-006 | Terminal integrada | Sesión PowerShell en Windows; mostrar stdout, stderr y código de salida |
| IDE-007 | Git básico | Estado, diff, stage, commit, ramas y log; sin push/merge automáticos |
| IDE-008 | Conexión a NEXARO AI Core | Estado de conexión, reconexión y errores comprensibles |
| IDE-009 | Asistente contextual | Preguntar sobre selección/archivo con contexto visible y limitado |
| IDE-010 | Propuestas de edición | Mostrar diff antes de aplicar; aceptar/rechazar/deshacer |
| IDE-011 | Historial de tareas | Identificador, estado, plan, eventos, archivos y resultado |
| IDE-012 | Pruebas y diagnóstico | Ejecutar comandos configurados y presentar resultados |
| IDE-013 | Seguridad de IPC | El renderer no tiene acceso Node ni filesystem directo |

### P1 — Software Factory

| ID | Requisito | Criterio de aceptación |
|---|---|---|
| IDE-020 | Analista de requisitos | Produce requisitos, supuestos, preguntas y criterios verificables |
| IDE-021 | Arquitecto y planificador | Desglosa en tareas pequeñas con dependencias |
| IDE-022 | Agente Developer | Propone cambios como patches; no escribe fuera del workspace |
| IDE-023 | QA independiente | Revisa y ejecuta pruebas sin aprobar su propio código |
| IDE-024 | Security Reviewer | Revisa dependencias, secretos, permisos y cambios de riesgo |
| IDE-025 | Aprobación por gates | Plan y cambios requieren las aprobaciones configuradas |
| IDE-026 | Ejecución aislada | El código no confiable se ejecuta en sandbox separado |
| IDE-027 | Autocorrección acotada | Reintentos limitados, misma tarea/modelo cuando proceda y parada explícita |
| IDE-028 | Informe de ejecución | Plan, diffs, pruebas, errores, modelo, tokens y duración |

### P2 — IDE avanzado

- LSP para autocompletado, diagnósticos, referencias y navegación.
- DAP para depuración con breakpoints, variables y stack.
- Vista de base de datos y herramientas de API.
- Workspaces con varios repositorios relacionados.
- Plantillas de proyectos.
- Instalador, actualizaciones y recuperación de sesiones.
- Integración de memoria de ingeniería con NEXARO SECOND BRAIN.

## 4. Tipos de proyecto y lenguajes

Prioridad inicial:
1. Python.
2. JavaScript y TypeScript.
3. HTML y CSS.
4. JSON, Markdown, YAML, SQL y shell como formatos de trabajo.

Java, PHP, C# y otros lenguajes se añadirán mediante servidores de lenguaje y perfiles de ejecución; no se promete soporte completo en el MVP.

El editor será propio en cuanto a interfaz y experiencia, pero usará CodeMirror 6 como motor de edición. No se desarrollará un motor de texto desde cero.

## 5. Requisitos no funcionales

### Seguridad
- Electron: `contextIsolation=true`, `sandbox=true`, `nodeIntegration=false`.
- CSP estricta; no cargar contenido remoto como código privilegiado.
- API IPC con métodos explícitos, esquemas validados y autorización por operación.
- El renderer no puede ejecutar comandos ni acceder directamente al filesystem.
- El acceso de agentes queda limitado al workspace aprobado.
- Canonicalizar rutas y bloquear traversal y symlinks que salgan del workspace.
- Secretos fuera de prompts, diffs, logs y telemetría.
- No montar Docker socket en el proceso backend ni en el renderer.
- Operaciones destructivas, publicación, push y despliegue requieren confirmación explícita.

### Fiabilidad
- Guardado atómico cuando sea posible.
- Recuperación de archivos no guardados y sesiones.
- Las tareas largas tienen estado persistente y cancelación.
- Errores de proveedor no bloquean la edición local.
- No declarar una tarea completada si no se ejecutaron las verificaciones requeridas.

### Rendimiento
- La edición y navegación básica no deben esperar a un modelo.
- La indexación será incremental y cancelable.
- El contexto enviado a modelos será selectivo, con límites explícitos.
- No ejecutar agentes en paralelo por defecto en equipos con CPU/RAM limitadas.

### Observabilidad
Cada ejecución registra: task_id, proyecto, versión de especificación, agente, modelo/proveedor, tokens cuando estén disponibles, latencia, comandos autorizados, archivos afectados, pruebas, resultado, aprobaciones y coste medido o marcado como no disponible.

## 6. Criterios globales de aceptación

Una entrega Factory se considera preparada para revisión cuando:
- Todos los criterios de aceptación aplicables están trazados a pruebas o quedan como no verificados.
- Linters y tests obligatorios terminan sin fallos.
- No hay vulnerabilidades críticas conocidas sin resolución o aceptación explícita.
- El diff está disponible y limitado al workspace.
- La revisión QA es independiente del agente implementador.
- Se ha generado un informe reproducible.
- No se ha realizado merge ni despliegue.

La cobertura de código se medirá por módulo y riesgo; no se exige 100 % universal.

## 7. Decisiones pendientes

| Decisión | Propuesta inicial | Estado |
|---|---|---|
| Workspace | Varios proyectos por workspace | Pendiente de confirmación |
| Modos | IDE y Factory conmutables | Recomendado; pendiente de confirmación |
| Terminal inicial | PowerShell en Windows | Propuesta |
| Backend local | Reutilizar NEXARO AI Core; conexión local | Por validar en diseño de integración |
| Empaquetado Python | Sidecar local o servicio Docker en desarrollo | Pendiente de prototipo |
| Memoria | SECOND BRAIN como fuente; memoria de ejecución separada | Propuesta |
| Lenguajes iniciales | Python, JS/TS, HTML/CSS | Propuesta |

## 8. Fuera de alcance del MVP

- Despliegue automático a producción.
- Integración automática de PRs.
- Ejecución de comandos arbitrarios por agentes sin autorización.
- Marketplace de plugins.
- Colaboración multiusuario en tiempo real.
- Reemplazar GitHub o Docker.
- Implementar desde cero un parser, motor de texto, terminal o depurador.
