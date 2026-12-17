# NEXARO IDE — Backlog inicial

- Estado: propuesta v0.1
- Prioridades: P0 bloquea MVP; P1 siguiente; P2 avanzado.
- Cada issue deberá incluir objetivo, alcance, criterio de aceptación, pruebas y riesgo.

## Épica E0 — Auditoría y decisiones

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-100 | P0 | Reconciliar README, IMPLEMENTATION_STATUS, ARCHITECTURE y API | — |
| IDE-101 | P0 | Revisar estado y checks de PR #61–#66 | — |
| IDE-102 | P0 | ADR de shell Electron y empaquetado FastAPI | — |
| IDE-103 | P0 | ADR de Workspace Broker y permisos | IDE-102 |
| IDE-104 | P0 | ADR de sandbox y resolución de AUD-001 | IDE-101 |
| IDE-105 | P1 | Definir contrato de eventos y tareas IDE | IDE-102 |

## Épica E1 — Desktop shell

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-110 | P0 | Crear aplicación Electron mínima | IDE-102 |
| IDE-111 | P0 | Configurar CSP, sandbox, contextIsolation y preload | IDE-110 |
| IDE-112 | P0 | Crear API IPC tipada y allowlist | IDE-111 |
| IDE-113 | P0 | Workbench, menú, paneles y temas | IDE-110 |
| IDE-114 | P0 | Persistir preferencias y geometría de paneles | IDE-113 |
| IDE-115 | P0 | Pruebas de seguridad del renderer e IPC | IDE-112 |

## Épica E2 — Workspace y editor

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-120 | P0 | Abrir y crear workspace local | IDE-112 |
| IDE-121 | P0 | Workspace Broker con validación de rutas | IDE-120 |
| IDE-122 | P0 | Project Explorer | IDE-121 |
| IDE-123 | P0 | Integrar CodeMirror 6 | IDE-113 |
| IDE-124 | P0 | Pestañas, dirty state, guardar y recuperar buffers | IDE-123 |
| IDE-125 | P0 | Búsqueda en archivo y navegación básica | IDE-123 |
| IDE-126 | P0 | Diff viewer y aplicación de patch aprobado | IDE-121, IDE-123 |

## Épica E3 — Herramientas de desarrollo

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-130 | P0 | Terminal xterm.js | IDE-113 |
| IDE-131 | P0 | Broker PTY para PowerShell | IDE-112 |
| IDE-132 | P0 | Git status, diff, log y ramas | IDE-121 |
| IDE-133 | P0 | Stage y commit con confirmación | IDE-132 |
| IDE-134 | P1 | Ejecutar pytest/ruff y mostrar Problems | IDE-131 |
| IDE-135 | P1 | Búsqueda global en workspace | IDE-121 |

## Épica E4 — Integración NEXARO AI

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-140 | P0 | Cliente API local con autenticación segura | IDE-102 |
| IDE-141 | P0 | Estado de conexión y reconexión | IDE-140 |
| IDE-142 | P0 | Panel AI Assistant con streaming | IDE-140 |
| IDE-143 | P0 | Contexto explícito de archivo/selección | IDE-121, IDE-142 |
| IDE-144 | P0 | Exclusión de secretos y límites de contexto | IDE-143 |
| IDE-145 | P0 | Propuestas de patch y revisión visual | IDE-126, IDE-143 |
| IDE-146 | P0 | Aplicar/rechazar/undo y protección contra archivo obsoleto | IDE-145 |

## Épica E5 — Software Factory

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-150 | P0 | Modelo de tarea y estados persistentes | IDE-105 |
| IDE-151 | P0 | Product Analyst y especificación | IDE-150 |
| IDE-152 | P0 | Planner con dependencias y criterios de aceptación | IDE-151 |
| IDE-153 | P0 | Gate de aprobación del plan | IDE-152 |
| IDE-154 | P0 | Developer produce patches | IDE-153, IDE-145 |
| IDE-155 | P0 | QA independiente y ejecución determinista de tests | IDE-154, IDE-134 |
| IDE-156 | P0 | Security Reviewer y gate de riesgo | IDE-155 |
| IDE-157 | P0 | Informe de ejecución, coste y tokens | IDE-150 |
| IDE-158 | P1 | Bucle de autocorrección con límite configurable | IDE-155 |

## Épica E6 — Sandbox y calidad

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-160 | P0 | Resolver AUD-001 del proxy Docker | IDE-104 |
| IDE-161 | P0 | Pruebas de aislamiento y escape | IDE-160 |
| IDE-162 | P0 | Runner efímero y limpieza de huérfanos | IDE-161 |
| IDE-163 | P1 | Integrar Code Validation Engine tras revisar la cadena PR | IDE-101, IDE-162 |
| IDE-164 | P1 | Retención y borrado de artefactos | IDE-163 |
| IDE-165 | P1 | Evaluación real de modelos en hardware objetivo | IDE-163 |

## Épica E7 — IDE avanzado

| ID | Prioridad | Tarea | Dependencia |
|---|---|---|---|
| IDE-170 | P1 | Cliente LSP Python | IDE-123 |
| IDE-171 | P1 | Cliente LSP TypeScript | IDE-123 |
| IDE-172 | P2 | Integración DAP | IDE-170 |
| IDE-173 | P1 | Workspaces multi-repositorio | IDE-120 |
| IDE-174 | P1 | Memory Center conectado a SECOND BRAIN | IDE-150 |
| IDE-175 | P2 | Plantillas de proyectos | IDE-173 |

## Primer vertical slice recomendado

No iniciar todas las épicas en paralelo. El primer flujo demostrable debe ser:

1. Abrir un proyecto Python.
2. Abrir y editar un archivo.
3. Seleccionar una función y pedir una mejora.
4. Recibir un patch sin modificar el archivo.
5. Revisar el diff y aprobarlo.
6. Ejecutar pytest en un entorno de prueba.
7. Mostrar resultado y permitir deshacer el cambio.

Este flujo prueba el valor central del producto antes de desarrollar el orquestador multiagente completo.
