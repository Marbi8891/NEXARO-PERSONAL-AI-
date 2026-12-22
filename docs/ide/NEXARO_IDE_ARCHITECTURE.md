# NEXARO IDE — Arquitectura técnica

- Estado: propuesta técnica v0.1
- Base auditada: `main` @ `efe7cf9785f9af3f09c34bb2e62f586ca4e7f369`
- Plataforma inicial: Windows 10/11
- Relación con NEXARO: cliente desktop independiente sobre NEXARO AI Core

## 1. Principios

1. Reutilizar servicios y contratos existentes antes de crear equivalentes.
2. Mantener el IDE funcional sin IA.
3. Separar interfaz, orquestación, acceso a archivos y ejecución de código.
4. Tratar toda salida de modelo, repositorio, terminal y herramienta como dato no confiable.
5. El modelo propone; código determinista valida; una persona autoriza acciones de riesgo.
6. No fusionar ni desplegar sin aprobación humana.
7. No convertir el monolito modular actual en microservicios sin necesidad demostrada.

## 2. Vista de contexto

```text
┌──────────────────────────── NEXARO IDE (Electron) ───────────────────────────┐
│ Renderer: Workbench, Explorer, CodeMirror, Git UI, Terminal UI, Agent Panel  │
│          │ IPC tipado y limitado                                             │
│ Main/Preload: ventana, permisos, filesystem broker, process broker, PTY      │
└───────────┬───────────────────────────────────────────────────────────────────┘
            │ API local autenticada / eventos
            ▼
┌────────────────────────── NEXARO AI Core (FastAPI) ──────────────────────────┐
│ Project Context │ AI Gateway/Router │ Task Orchestrator │ Policy/Audit       │
│ Agent Runtime   │ Memory Adapter    │ Task Store        │ Event Stream       │
└───────────┬───────────────────────────────┬──────────────────────────────────┘
            │                               │
            ▼                               ▼
    Workspace Broker                  Execution Broker
    (operaciones acotadas)            (runner aislado)
            │                               │
            ▼                               ▼
    Workspace local                    Sandbox efímero
    (raíz autorizada)                  sin red por defecto
            │
            ▼
    Git CLI / LSP / DAP / herramientas de proyecto
```

El diagrama es lógico. La implementación puede ejecutar algunos componentes en el proceso principal de Electron o en procesos auxiliares, según las pruebas de aislamiento y empaquetado.

## 3. Componentes del Desktop

### 3.1 Electron Main
Responsabilidades:
- Crear ventanas y ciclo de vida de la aplicación.
- Gestionar configuración local y workspaces.
- Exponer IPC mediante una allowlist.
- Coordinar filesystem, procesos y pseudo-terminales.
- Validar que una ruta pertenece al workspace permitido.
- Mantener la autoridad final sobre operaciones locales.

No contendrá prompts, lógica de negocio de agentes ni credenciales de proveedores.

### 3.2 Preload
- Expone una API mínima mediante `contextBridge`.
- Valida tipos y tamaño de mensajes.
- No expone `require`, `process`, filesystem ni shell genéricos.
- Cada operación tiene nombre, esquema y permisos concretos.

### 3.3 Renderer / Workbench
Tecnologías:
- HTML, CSS y JavaScript ES Modules.
- Componentes propios y sistema visual NEXARO.
- CodeMirror 6 como motor del editor.
- xterm.js como terminal visual.
- Estado de UI por módulos; no duplicar estado de tareas en varias vistas.

Paneles:
- Project Explorer.
- Editor y pestañas.
- Search.
- Source Control.
- Run/Debug.
- Terminal.
- Problems/Tests.
- AI Assistant.
- Agent Manager.
- Execution History.

La interfaz será personalizable, con distribución inicial inspirada en PyCharm y panel agéntico inspirado en Cursor.

### 3.4 Workspace Broker
Es la única puerta para leer/escribir archivos del proyecto desde agentes.
- Opera dentro de una raíz abierta y autorizada.
- Normaliza rutas y comprueba límites tras resolver symlinks.
- Rechaza traversal, rutas absolutas externas y archivos protegidos.
- Proporciona operaciones declarativas: read, list, search, propose_patch, apply_approved_patch.
- No ofrece una herramienta genérica de shell.
- Los cambios se presentan como diff y requieren aprobación según política.

El renderer puede editar archivos por medio de este broker; los agentes no obtienen acceso directo al disco.

### 3.5 Process/Terminal Broker
- Ejecuta comandos iniciados por el usuario en sesiones visibles.
- El agente no hereda automáticamente permisos de la terminal del usuario.
- Los comandos sugeridos por IA requieren revisión y confirmación.
- Registra ejecutable, argumentos, cwd, entorno permitido, hora y código de salida.
- Los secretos se filtran del entorno de procesos de agentes.
- PowerShell será el shell inicial en Windows.

## 4. Integración con NEXARO AI Core

NEXARO AI Core conserva:
- AI Gateway y proveedores.
- AI Router y medición de uso.
- Identidad, autorización y auditoría.
- Orquestación de tareas y agentes.
- Políticas y gates de aprobación.
- Adaptador a SECOND BRAIN.

El IDE es un cliente, no una segunda implementación del gateway.

### Comunicación
- REST para operaciones y consulta de estado.
- SSE o WebSocket para eventos de ejecución y streaming.
- Identificador estable `task_id` y `run_id`.
- Idempotency key para crear tareas/reintentar solicitudes.
- Reconexión con cursor de evento; el cliente recupera estado desde API si pierde eventos.

### Contratos iniciales propuestos
- `GET /api/ide/health`
- `POST /api/ide/workspaces`
- `GET /api/ide/workspaces/{id}`
- `POST /api/ide/tasks`
- `GET /api/ide/tasks/{id}`
- `POST /api/ide/tasks/{id}/approve-plan`
- `POST /api/ide/tasks/{id}/cancel`
- `GET /api/ide/tasks/{id}/events`
- `POST /api/ide/patches/{id}/approve`
- `POST /api/ide/patches/{id}/reject`

Estas rutas son contratos propuestos, no endpoints existentes. Antes de implementarlas se comprobará si las rutas actuales de proyectos, agentes, tareas o code validation pueden ampliarse sin duplicar recursos.

## 5. Software Factory

Roles lógicos:
- Product Analyst: requisitos, supuestos, preguntas y criterios.
- Architect: arquitectura, restricciones y decisiones.
- Planner: tareas, dependencias y orden.
- Developer: cambios de código.
- QA: pruebas y revisión independiente.
- Security Reviewer: amenazas, secretos y dependencias.
- Documentation: documentación de cambios.
- Memory Curator: propone lecciones; no las publica automáticamente.

El Orchestrator decide qué roles necesita cada tarea. Los roles no implican procesos/modelos separados: podrán ser etapas del mismo flujo para reducir coste.

### Flujo y estados
```text
RECEIVED
  -> ANALYZING
  -> NEEDS_INPUT | SPEC_READY
  -> PLAN_READY
  -> AWAITING_PLAN_APPROVAL
  -> IMPLEMENTING
  -> VALIDATING
  -> REVIEWING
  -> AWAITING_CHANGE_APPROVAL
  -> READY_FOR_MERGE
  -> COMPLETED

Estados terminales alternativos:
FAILED, CANCELLED, BLOCKED, REJECTED
```

Cada transición valida precondiciones en el servidor. Un agente no puede cambiar por sí solo el estado a aprobado.

### Reintentos
- Fallo determinista (lint/test): devolver salida estructurada y permitir un número acotado de correcciones.
- Fallo de QA: crear tareas de corrección concretas y volver a validar.
- Fallo de seguridad crítico: bloquear entrega y requerir intervención humana.
- Falta de contexto o dependencias: detenerse; no inventar ni corregir a ciegas.
- Límite de intentos, tiempo, tokens y presupuesto configurable por proyecto.

## 6. Editor y servicios de lenguaje

### CodeMirror 6
Se utilizará como núcleo de edición con extensiones para:
- Python, JavaScript, TypeScript, HTML, CSS, JSON, Markdown, YAML y SQL.
- Búsqueda, múltiples selecciones, bracket matching, folding y diagnósticos.
- Diff view y decoraciones de cambios propuestos.
- Estado de documento y recuperación de buffers.

La experiencia será propia; no se implementará un motor de texto desde cero.

### LSP
Fase posterior. Los language servers se ejecutan como procesos aislados gestionados por el Process Broker. El cliente LSP se comunicará mediante adaptadores explícitos; el servidor no obtiene acceso general al workspace ni a la red.

### DAP
Fase posterior. Adaptador de depuración independiente del editor. El MVP no promete depuración integrada.

## 7. Git

Git CLI será la fuente de verdad.
- Estado, diff, historial, ramas, stage y commit.
- El IDE no altera archivos fuera del repositorio/workspace autorizado.
- Push, merge, tag y release requieren confirmación explícita.
- No se reescribe historial automáticamente.
- Las operaciones del agente se realizan en una rama de trabajo y se registran.

GitHub API se utilizará para PRs y metadatos cuando esté conectado; no sustituye al Git local.

## 8. Ejecución y sandbox

Separar tres clases de ejecución:
1. Terminal manual visible y autorizada por el usuario.
2. Herramientas deterministas del IDE (linters, tests, Git read-only).
3. Código generado o no confiable ejecutado en sandbox.

No reutilizar el Docker socket desde el backend principal. La rama de Code Validation propone runner + proxy, pero la auditoría del 1-12-2026 identifica que el proxy filtra rutas, no valida el cuerpo de creación del contenedor. Antes de usarlo con agentes debe diseñarse un broker con validación estricta del cuerpo o un daemon aislado/rootless, y repetir pruebas de seguridad.

El sandbox debe:
- Ser efímero, sin red por defecto, sin secretos ni montajes del host.
- Usar imagen fijada por digest y dependencias fijadas.
- Aplicar límites de CPU, RAM, procesos, disco y tiempo.
- Ejecutar con usuario no privilegiado y filesystem de solo lectura.
- Destruir el entorno al finalizar y limpiar huérfanos.
- Tratar el resultado de tests como evidencia, no como prueba absoluta contra código malicioso.

## 9. Persistencia

Separar datos por dominio:
- IDE local: preferencias, geometría, pestañas, workspaces y estado de UI.
- NEXARO Core: tareas, eventos, aprobaciones, auditoría y uso de modelos.
- Workspace: código fuente y archivos del usuario; no duplicarlos en la base de datos.
- SECOND BRAIN: conocimiento de referencia y documentos seleccionados.

No crear un segundo sistema genérico de memoria. El historial de ejecuciones y los artefactos de tarea serán datos operativos; las lecciones aprobadas se publicarán en SECOND BRAIN con procedencia y versión.

## 10. Tecnologías

| Capa | Tecnología | Estado |
|---|---|---|
| Desktop | Electron | Propuesta |
| UI | HTML/CSS/ES Modules | Reutilizar enfoque existente |
| Editor | CodeMirror 6 | Propuesta |
| Terminal UI | xterm.js | Propuesta |
| PTY | node-pty o broker equivalente | Prototipo requerido |
| Backend | FastAPI existente | Reutilizar |
| Eventos | SSE inicialmente; WebSocket si se requiere bidireccionalidad | Propuesta |
| Modelos | AI Gateway / Ollama / proveedores existentes | Reutilizar |
| Ejecución | Runner aislado con broker de Docker endurecido | Bloqueado hasta revisión |
| Git | Git CLI + GitHub API | Propuesta |
| Persistencia | SQLite existente | Reutilizar inicialmente |
| Tests | pytest + pruebas de renderer/Electron | Definir en MVP |

No se añadirá React, una base de datos nueva, Redis ni un vector store al MVP sin un ADR que demuestre la necesidad.

## 11. Estructura objetivo

```text
apps/
  desktop/
    electron/
      main/
      preload/
      ipc/
    renderer/
      workbench/
      editor/
      explorer/
      terminal/
      source_control/
      assistant/
      agents/
      testing/
    tests/
services/
  workspace_broker/
  execution_broker/
packages/
  ide_contracts/
  editor_extensions/
  event_protocol/
docs/ide/
```

Es una estructura objetivo, no una instrucción para mover el repositorio actual. La auditoría de implementación definirá dónde encaja cada módulo sin romper las reglas de dependencias de NEXARO.

## 12. Decisiones de arquitectura pendientes

- Confirmar si Electron puede arrancar y supervisar FastAPI como sidecar empaquetado o si el MVP se conecta al backend Docker local.
- Elegir estrategia de empaquetado de Python y actualizaciones.
- Definir permisos exactos por operación y por agente.
- Resolver el riesgo del Docker Socket Proxy.
- Confirmar soporte de múltiples workspaces y proyectos.
- Elegir cliente LSP y estrategia de gestión de language servers.
- Definir modelo de autenticación local entre Desktop y API.
