# ADR-0027: Proyectos, contexto visible y launcher de experiencias

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

El documento maestro «NEXARO AI — Master Product Implementation» (2026-11-29) pide 18 experiencias
integradas por Proyectos, Contexto, AI Router, Memoria y Agentes, y prohíbe a la vez interfaces vacías,
datos simulados y funciones sin backend. El propietario eligió (2026-11-29) **construir por capas reales**:
primero la base compartida, después una experiencia por iteración, en una rama apilada sobre el PR #31.

## Decisión

### Proyectos (núcleo compartido)

- Migración 14 (SQLite y PostgreSQL): tabla `projects` (propietario, nombre único por usuario,
  descripción, instrucciones, organización de documentos, agente y modelo preferidos) y
  `conversations.project_id` (`ON DELETE SET NULL`). Triggers en ambos motores: una conversación solo
  entra en un proyecto **del mismo propietario**.
- API: `GET/POST /api/projects`, `GET/PATCH/DELETE /api/projects/{id}`,
  `PUT /api/conversations/{id}/project`. Un proyecto ajeno es 404. La organización de documentos exige
  `documents:read` al guardarla. Borrar un proyecto conserva sus conversaciones.
- Chat: `project_id` en `POST /api/chat` y `/api/chat/stream` **solo al crear** la conversación; después
  manda el proyecto guardado. Las conversaciones de claves de API no entran en proyectos.

### Contexto controlado y visible

- Las instrucciones del proyecto van al final del prompt de sistema, delimitadas (`<proyecto>`, sin
  poder cerrar el delimitador) y subordinadas a las reglas de la plataforma, como las de un agente
  personal (ADR-0024).
- Los documentos del proyecto **nunca se consultan solos**: el chat preselecciona la organización y la
  consulta sigue siendo opt-in por mensaje, con el permiso comprobado cada vez.
- El evento `start` del streaming incluye `context` (campo aditivo; no cambia la secuencia de eventos):
  proyecto (id, nombre, si tiene instrucciones), organización de documentos consultada, agente y modelo.
  La interfaz lo muestra en el panel «Contexto» junto con el proveedor (local o nube).
- `GET /api/conversations/{id}` incluye `conversation.project` (aditivo).

### Experiencias

- `frontend/js/experiences.js`: catálogo de las experiencias **que funcionan hoy** y preferencias por
  usuario (fijadas en la barra lateral, ocultas, recientes) en el navegador. `#/experiences` permite
  buscar, fijar y ocultar. La barra lateral queda compacta: nueva conversación, Proyectos, Experiencias y
  las fijadas.

## Experiencias pendientes (no se muestran hasta tener backend real)

| Experiencia | Qué falta | Bloqueo |
|---|---|---|
| Writing | Documentos editables con versiones y edición asistida | Ninguno: solo modelo local |
| Data Lab | Carga CSV/JSON, vista previa, estadísticas y gráficos en el cliente | Ninguno: solo modelo local |
| Prompt Studio | Pruebas y comparación sobre la biblioteca existente | Depende de Model Arena |
| Model Arena | Mismo prompt contra varios modelos, latencia y tokens (ya se miden) | Varios modelos instalados |
| Workspace / Code | Explorador y editor de archivos de proyecto; sin terminal simulada | Almacenamiento de archivos por proyecto |
| Research | Fuentes externas | **Proveedor de búsqueda web (NEEDS_HUMAN)** |
| Automations | Disparadores, condiciones, acciones, registros | Planificador y límites de seguridad |
| Security Lab | Análisis de logs, alertas e informes defensivos | Integración Wazuh (planificada) |
| Voice | Dictado y respuesta hablada | **Proveedor STT/TTS (NEEDS_HUMAN)** |
| Image Studio | Generación y análisis | **Proveedor de imagen (NEEDS_HUMAN)** |
| Learning, Business, Personal Assistant, Creator | Modelos de datos propios | Priorización del propietario |

Pendiente de la base: **AI Router por tipo de tarea** (hoy: ruta configurada con respaldo y elección
manual), **memoria de proyecto/usuario** (hoy: historial de la conversación y documentos opt-in;
ADR de memoria anterior: se descartó memoria invisible) y **entitlements por plan** (no implementados).

## Consecuencias

- Tests: `tests/integration/test_projects.py`, `tests/security/test_project_isolation.py` (exigido
  por el inventario de rutas con identificador) y escenarios de navegador de proyectos y experiencias.
- El DDL de PostgreSQL se valida con un servidor real en CI (`NEXARO_REQUIRE_POSTGRES=1`).
