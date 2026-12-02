# ADR-0045: Agent Runtime, Context Manager y roles especializados

Estado: propuesto en rama `security/agent-runtime-audit`  
Fecha: 2026-12-02

## Contexto
El Router existente selecciona un modelo según la tarea, pero no despacha agentes. APEX genera planes deterministas, sin ejecutar ni persistir operaciones. El chat no debe afirmar que ha cambiado un repositorio o ejecutado pruebas si el backend no lo confirma.

## Decisión inicial
- Separar selección de rol de selección de modelo. Los roles son Conversational, Planning, Software Engineer, Security Engineer, QA y GitHub.
- Asignar herramientas por rol con allowlist. Una herramienta no configurada aparece como bloqueada y no se simula.
- Registrar cada operación con UUID, propietario, herramienta, parámetros, estado, código de salida, resultado, evidencia y timestamps.
- Marcar VERIFIED únicamente tras código de salida cero y evidencia estructurada del ejecutor.
- Persistir contexto por proyecto en categorías explícitas: objetivo, especificación, requisito, decisión arquitectónica, estado de ejecución, tarea pendiente y resultado anterior.
- Marcar el contenido recuperado como no confiable; nunca puede modificar políticas ni instrucciones del sistema.

## Límites de la primera implementación
GitHub, Docker, escritura de archivos, commits y PR todavía no tienen adaptadores en Agent Runtime. pytest permanece bloqueado hasta disponer de un sandbox separado del backend. El router de roles es determinista y aún no orquesta conversaciones multiagente ni ejecuta una tarea completa.
