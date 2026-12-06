# Revisión de integración: PR #93 Agent Runtime

**Fecha:** 2026-12-06  
**PR revisada:** [#93](https://github.com/Marbi8891/NEXARO-PERSONAL-AI-/pull/93)  
**HEAD revisado:** `5ff189b03403877e2876cb4f698358f7da2e4a4b`  
**Rama revisada:** `security/agent-runtime-audit`  
**Resultado:** reutilizable con cambios; no integrar directamente

## 1. Estado de Git

La comparación de la rama de PR #93 con el `main` consultado (`a9264a594b240d68eb9e0e1c732a56bdc7e8f23e`) indica:

- 58 commits por delante.
- 137 commits por detrás.
- Merge base: `2a05b5e0b1289a105660b5c0f90846ad8c71c5a6`.
- No hay workflow runs asociados al HEAD revisado en la consulta realizada.

La antigüedad de la rama impide integrarla directamente. Los cambios deben portarse selectivamente desde una rama nueva creada sobre el `main` vigente. No hacer merge ni rebase automático sin revisar los solapamientos.

El registro de migraciones SQLite de `main` llega actualmente a la versión 22. La PR añade 23 y 24; no se observó colisión de versión en el registro consultado, pero hay que validar el estado de migraciones y los esquemas en la rama reconciliada.

## 2. Componentes que merece la pena conservar

- Clasificación determinista de roles y separación conceptual entre rol y selección de modelo.
- Journal de operaciones con identificador, propietario, estado, código de salida y evidencia.
- Persistencia de contexto por proyecto.
- Estados explícitos y recuperación de operaciones interrumpidas sin reejecución automática.
- Allowlist cerrada, `shell=False`, timeout y ausencia de comandos arbitrarios.
- Bloqueo de pytest, GitHub, Docker, escritura y terminal genérica mientras no existan sandboxes/adaptadores.
- Delimitación del contexto recuperado como dato no confiable.
- Tests para traversal, symlinks, ownership del journal, redacción y recuperación.

Estos elementos son una base de diseño; no equivalen a una certificación de seguridad ni a una orquestación multiagente completa.

## 3. Hallazgos bloqueantes

### R1 — Workspace común entre usuarios

`compose.yaml` monta un volumen único `nexaro_agent_workspaces:/workspaces`. El router `agent_operations.py` instancia `ToolExecutionEngine(Path(workspace))` sin derivar un subdirectorio del usuario o proyecto. La propiedad del journal no aísla los archivos.

**Riesgo:** si varios usuarios autenticados utilizan la API, pueden inspeccionar el mismo workspace. El aislamiento del contexto y del journal no resuelve el aislamiento del filesystem.

**Corrección requerida:**
- Resolver el workspace desde la identidad autenticada y un proyecto autorizado, nunca desde un path libre enviado por el cliente.
- Crear y validar directorios por usuario/proyecto con permisos restrictivos y sin seguir symlinks.
- Comprobar ownership en cada operación.
- Añadir pruebas negativas entre dos usuarios y dos proyectos, incluidas rutas manipuladas y enlaces simbólicos.
- Mantener la ejecución de herramientas desactivada hasta que esas pruebas pasen.

### R2 — Aprobación controlada por el cliente

`OperationRequest.approved` es un booleano aceptado en el cuerpo HTTP y se pasa directamente a `ToolRequest`.

**Riesgo:** una bandera enviada por el cliente no acredita una aprobación humana ni una política del servidor. Aunque pytest esté bloqueado en la implementación actual, este patrón no puede habilitar futuras operaciones de escritura, GitHub o Docker.

**Corrección requerida:**
- El cliente solicita una aprobación; no puede emitirla.
- El backend crea un registro de aprobación asociado al usuario autenticado.
- Vincularlo a herramienta, acción, parámetros canónicos, proyecto/workspace y digest de operación.
- Añadir vencimiento, uso único, estado revocable y registro de auditoría.
- Revalidar permisos y digest justo antes de ejecutar.
- Añadir pruebas de replay, expiración, cambio de parámetros, cambio de usuario y cambio de destino.

### R3 — Captura de procesos sin límite de memoria

`_command()` utiliza `subprocess.run(capture_output=True)` y recorta la salida después de que el proceso termina.

**Riesgo:** `MAX_OUTPUT_CHARS` limita lo que se persiste, pero no la memoria consumida mientras se captura stdout/stderr. Git diff y Ruff pueden generar salidas grandes. El timeout no limita memoria, CPU, procesos hijos ni tamaño de entrada.

**Corrección requerida:**
- Capturar stdout/stderr en streaming con límite duro de bytes.
- Limitar tamaño del repositorio/árbol inspeccionable, tiempo y procesos.
- Aplicar límites de CPU/memoria y aislamiento real del proceso.
- Si no se puede aislar, mantener las herramientas de proceso deshabilitadas en el backend de la API.

## 4. Límites funcionales que deben reflejarse en el producto

- `route_task()` es un clasificador determinista de texto; devuelve un rol y una secuencia sugerida.
- El workflow devuelto no ejecuta agentes en cadena ni implementa coordinación multiagente.
- El endpoint de operaciones permite llamadas tipadas directas, pero no está conectado al ciclo completo de chat/APEX.
- GitHub y Docker aparecen como roles/herramientas bloqueados, no como integraciones funcionales.
- pytest sigue bloqueado incluso cuando el cliente manda `approved=true`.
- La memoria de proyecto almacena y recupera datos; no existe consolidación automática de resultados en decisiones/tareas.

La interfaz debe describir estas capacidades como routing, contexto persistente y ejecución limitada, no como autonomía multiagente completa.

## 5. Validación pendiente

No se encontraron workflow runs asociados al HEAD `5ff189b...` en la consulta realizada. Los runs antiguos mencionados en la descripción de la PR no validan ese SHA.

En la rama reconciliada ejecutar y guardar evidencia de:
- Ruff check y format.
- Mypy.
- Pytest completo con cobertura.
- Validación real de DDL PostgreSQL si el proyecto mantiene ese backend.
- Tests de frontend contra API.
- Bandit y pip-audit.
- Build y arranque Docker.
- Trivy sobre imagen y configuración.

La revisión debe repetirse sobre el SHA exacto que se proponga fusionar.

## 6. Plan de portado recomendado

1. Crear una rama desde el `main` vigente.
2. Portar primero contratos y modelos del journal, revisando convenciones actuales de base de datos.
3. Portar contexto persistente con ownership verificado y límites de almacenamiento.
4. Portar los ejecutores solo después de resolver el workspace por usuario/proyecto.
5. Sustituir la bandera `approved` por aprobaciones backend ligadas al digest.
6. Implementar captura acotada y aislamiento de procesos; si no está disponible, mantener los ejecutores bloqueados.
7. Integrar con chat/APEX únicamente después de que el runtime pase las pruebas de aislamiento y autorización.
8. Ejecutar CI completo y revisión de seguridad en el HEAD final.

## 7. Decisión

**No fusionar PR #93.** Conservar su diseño y portar selectivamente lo útil a una rama nueva basada en `main`. Los tres bloqueos R1–R3 son criterios de aceptación, no tareas opcionales posteriores al lanzamiento.
