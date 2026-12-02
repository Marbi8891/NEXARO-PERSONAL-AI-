# Auditoría del sistema de agentes y ejecución

Fecha: 2026-12-02  
Base auditada: `main` en `2a05b5e0b1289a105660b5c0f90846ad8c71c5a6`  
Rama de trabajo: `security/agent-runtime-audit`

## Hallazgos confirmados en el código de main

1. **Los agentes no tienen ejecución de herramientas de desarrollo.** `products/personal_ai/agents.py` declara agentes general, developer, security, research, productivity, data y tutor. La única herramienta registrada es `documents`; los perfiles de desarrollo no pueden inspeccionar ni modificar repositorios.
2. **El Router selecciona modelos, no agentes ni flujos de trabajo.** `packages/ai_gateway/router.py` clasifica coding/writing/reasoning/general y selecciona modelos instalados. No despacha a QA, GitHub o agentes de planificación.
3. **APEX es solo un planificador determinista.** `products/reasoning/planner.py` y `routers/reasoning.py` generan planes sin modelo, ejecución, persistencia ni verificador. El propio endpoint declara estas limitaciones.
4. **No existe un registro persistente de operaciones ejecutadas.** La auditoría existente registra eventos de negocio, pero no conserva una cadena operation-id/tool/parameters/status/exit-code/evidence para cada herramienta.
5. **El prompt base declara que no hay herramientas integradas.** Esto es coherente con la capacidad disponible en main y evita que el modelo anuncie acciones inexistentes, pero también confirma que el chat no es un agente de ingeniería ejecutor.
6. **Contexto de proyecto parcial.** El servicio de chat carga el contexto del proyecto asociado a la conversación, pero no hay un almacén general de objetivos, decisiones, tareas y resultados con recuperación por proyecto.

## Cambios añadidos en esta rama

- Agent Router determinista con roles Conversational, Planning, Software Engineer, Security Engineer, QA, GitHub y Research. Los flujos de desarrollo incluyen planificación y QA. La ruta devuelve herramientas configuradas y bloqueadas por separado.
- Context Manager persistente por proyecto con objetivos, especificaciones, requisitos, decisiones arquitectónicas, estado de ejecución, tareas pendientes y resultados anteriores. El chat recupera hasta 20 entradas y 12.000 caracteres para el proyecto asociado a la conversación.
- El contexto recuperado se incorpora al prompt como datos no confiables, con delimitadores y advertencia explícita. No modifica políticas ni permisos.
- Endpoints autenticados para registrar/recuperar contexto y para previsualizar la ruta de agentes.

## Primer cambio de esta rama

Se añade el núcleo inicial de Agent Runtime: estados tipados, journal SQLite versionado, endpoint autenticado y ejecutores backend cerrados para lectura de workspace, git status/diff y pytest/ruff. Ruff se ejecuta como análisis estático. pytest permanece bloqueado incluso con aprobación hasta disponer de un sandbox separado del backend, porque los tests pueden ejecutar código arbitrario. Los comandos habilitados se invocan como argv con `shell=False`, timeout y entorno mínimo. Las operaciones no configuradas (GitHub, Docker, terminal genérica y escritura) quedan BLOCKED; no se simulan. El workspace se configura con `NEXARO_AGENT_WORKSPACE_ROOT` apuntando a un directorio absoluto.

## Límites de esta entrega

- El endpoint autenticado `POST /api/agent-operations` y `GET /api/agent-operations/{id}` ya llama al motor backend. El motor todavía no está conectado al endpoint de chat ni al ciclo de vida de tareas APEX.
- GitHub y Docker necesitan adaptadores reales, gestión de credenciales y permisos explícitos. pytest requiere un sandbox aislado antes de habilitarse. El rol GitHub se selecciona, pero sus operaciones permanecen bloqueadas hasta implementar el adaptador.
- La lectura filesystem usa validación de ruta y rechazo de symlinks; para escrituras concurrentes se requerirán operaciones por descriptor de directorio y aprobación ligada al hash.
- El journal registra parámetros tipados y resultados; no debe almacenar secretos ni cuerpos completos de repositorios. El output se limita.
- No se ha ejecutado CI ni la suite desde este entorno. La creación de archivos en GitHub no equivale a validar el código.

## Estado de validación (última revisión)
- Run inicial `46932571590` sobre el commit `6436d2b`: el job `quality` falló en `ruff check` por secuencias de salto de línea escapadas y líneas demasiado largas. Se corrigieron los errores identificados.
- Run `46933422495` quedó en estado `queued` sobre el commit `bbf89f7`; no valida los commits posteriores.
- El HEAD actual de la rama es posterior a ese run. No hay checks completados asociados al HEAD actual, por lo que Ruff, Mypy, pruebas, Bandit, frontend y Docker siguen pendientes de validación.

## Criterio de aceptación de la fase

Una operación solo llega a VERIFIED si el ejecutor backend devuelve exit code 0 y evidencia estructurada. Una respuesta del modelo, un comando propuesto o un mensaje de texto no constituyen evidencia. VERIFIED significa que la operación concreta se ejecutó y fue comprobada; no significa que la tarea global haya satisfecho todos sus criterios.
