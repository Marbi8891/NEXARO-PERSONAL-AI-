# Mapa de integración del ecosistema NEXARO

- **Fecha:** 2026-11-29 · **Decisión:** ADR-0029 · **Inventario:** [integration-inventory.md](integration-inventory.md)
- `system-overview.md` describe la arquitectura **objetivo**. Este documento describe la **real**,
  con lo que está conectado hoy, cómo, y lo que falta. Si discrepan, manda este.

## 1. Arquitectura actual

Un solo backend FastAPI, un solo frontend (ES modules, sin framework), una base SQLite o
PostgreSQL y Ollama. No hay otro servicio y ninguna experiencia necesita uno.

```mermaid
flowchart TD
    subgraph Frontend [Frontend único: frontend/js]
        CHAT[Chat] --- WR[Writing] --- DL[Data Lab] --- KN[Conocimiento] --- PRJ[Proyectos]
    end
    Frontend -->|api.js, sesión + Origin| API[FastAPI: routers]
    API --> AUTH[Identidad, organizaciones, permisos, claves]
    API --> SVC[Servicios de aplicación\nPersonalAIService · complete_once · documentos · proyectos · writing]
    SVC --> CTX[Ensamblado de contexto\nbuild_system_prompt · historial con presupuesto · docs.search]
    CTX --> GW[AI Gateway\nrutas · respaldo · timeout · cortacircuitos · política de nube]
    GW --> OLL[Ollama local]
    GW -.opcional.-> CLOUD[Bedrock / SageMaker]
    GW --> USAGE[(model_usage\nexperiencia · agente · proyecto)]
    API --> AUDIT[(audit_events)]
    SVC --> DB[(SQLite / PostgreSQL)]
    DL -.datos solo en el navegador.-> DL
```

## 2. Servicios compartidos y quién los usa

| Servicio | Módulo | Chat | Writing | Data Lab | Conocimiento | API v1 |
|---|---|---|---|---|---|---|
| Sesión, `Origin`, límites | `deps.py`, `limits.py` | ✓ | ✓ | ✓ | ✓ | clave de API |
| Guardia de temas | `guard.py` | ✓ | ✓ | ✓ | ✓ | ✓ |
| Generaciones simultáneas por usuario | `acquire_generation` | ✓ | ✓ | ✓ | ✓ | ✓ |
| Prompt por capas | `build_system_prompt` | ✓ | ✓ | ✓ | — | ✓ |
| Proyecto (instrucciones, agente, modelo) | `projects.py` | ✓ | ✓ | ✓ (opcional) | — | — |
| AI Gateway | `ai_gateway` | ✓ | ✓ | ✓ | ✓ | ✓ |
| Registro de uso con atribución | `UsageStore` | `chat` | `writing` | `datalab` | `knowledge` | `api` |
| Recuperación de documentos | `docs.search` | ✓ (opt-in) | escribe | — | ✓ | ✓ |
| Auditoría | `record_event` | ✓ | ✓ | — | ✓ | ✓ |

## 3. Contratos

Los contratos HTTP están en `API.md`. Contratos internos que una experiencia nueva debe usar en vez
de crear los suyos:

- **Llamar al modelo:** `complete_once(ctx, user, rules=..., message=..., screened=..., experience=..., model=None, agent=..., project=None)`.
  Para conversaciones con historial, `PersonalAIService.chat/open_stream`. Nunca un proveedor directo.
- **Contexto de proyecto:** `project_context(db, user_id, project_id)` (404 si es ajeno) y
  `preferred_agent(project, default)`.
- **Conocimiento:** `docs.search(db, organization_id, query, limit)` para leer;
  `POST /api/organizations/{org}/documents` (permiso `documents:write`) para escribir.
- **Agentes:** `AgentProfile` (integrado, personal o de organización) con `tools` ⊆ las del agente base.
- **Uso:** los campos `experience` (`chat`, `api`, `writing`, `datalab`, `knowledge`), `agent` y `project_id` de `CompletionRequest`; el gateway los
  guarda sin el contenido.

## 4. Relaciones en la base de datos

```mermaid
erDiagram
    users ||--o{ projects : posee
    users ||--o{ conversations : posee
    users ||--o{ writing_documents : posee
    projects |o--o{ conversations : agrupa
    projects |o--o{ writing_documents : agrupa
    writing_documents ||--o{ writing_versions : versiona
    organizations ||--o{ memberships : tiene
    users ||--o{ memberships : pertenece
    organizations ||--o{ documents : contiene
    documents ||--o{ document_chunks : indexa
    projects }o--o| organizations : "documentos del proyecto"
    model_usage }o--o| projects : "atribución (sin FK)"
```

Garantías: triggers en SQLite y PostgreSQL impiden meter una conversación o un documento de
Writing en un proyecto de otro usuario. `model_usage.project_id` no tiene clave foránea a propósito:
es histórico y borrar un proyecto no debe borrar ni bloquear su uso.

## 5. Flujos

**Contexto.** Experiencia → servicio → `build_system_prompt(agente, instrucciones del agente,
proyecto)` + reglas de la experiencia → mensaje del usuario con los datos delimitados (`<texto>`,
`<datos>`, `<fragmento>`) → gateway. Cada capa queda subordinada a las anteriores. El chat añade
historial con presupuesto de caracteres y, solo si el usuario lo activa, fragmentos de documentos.

**AI Router.** Sin modelo elegido: la cadena de rutas configurada con respaldo. Con modelo elegido
(por el usuario, la conversación, el agente o el proyecto): solo el proveedor principal, sin
respaldo, y 422 si no está instalado. Precedencia en Writing y Data Lab: el modelo de la petición,
después el del proyecto, después automático.

**Agente.** Chat: el elegido o el del proyecto (incluidos personales y de organización con
`agents:run`). Writing y Data Lab: el agente **integrado** preferido del proyecto o el propio de la
experiencia (`productivity`, `data`).

**Herramientas.** Hoy solo `documents`: el usuario la activa, el backend comprueba que el agente
la tiene y que el usuario tiene `documents:read`, y audita `agent.tool`.

**Archivos.** No hay almacenamiento de archivos: un adjunto del chat o de Conocimiento se convierte
en documento de texto de una organización; Data Lab no sube nada.

**Proyecto.** Agrupa conversaciones y documentos de Writing; aporta instrucciones, organización de
documentos, agente y modelo a chat, Writing y Data Lab. La página del proyecto lista ambos.

## 6. Fronteras de seguridad

- Usuario: conversaciones, proyectos y documentos de Writing son del propietario; lo ajeno es 404.
- Organización: conocimiento, agentes de organización, prompts, gastos y claves; permisos por rol
  comprobados en el backend en cada petición.
- Plataforma: `/api/admin/*` solo para administradores.
- Modelo: todo lo que el usuario aporta viaja como datos delimitados; nada de lo que devuelve el
  modelo se interpreta como HTML ni como orden.
- Solo hay tres puntos que llaman al modelo (`PersonalAIService`, `complete_once` y
  `/documents/ask`) y los tres usan `ctx.provider`, que en la aplicación es el gateway. Los tests de
  `tests/integration/test_ecosystem_integration.py` comprueban la atribución de cada experiencia.

## 7. Integraciones pendientes

| Integración | Qué falta | Bloqueo |
|---|---|---|
| Almacenamiento de archivos común | Diseño de dónde y cómo se guardan (volumen, cuotas, retención, borrado, antivirus) | **NEEDS_HUMAN**: decisión de arquitectura y de datos personales |
| Data Lab → archivos | Depende de lo anterior; hoy es deliberadamente local (ADR-0028) | Lo anterior + DECISION REVIEW de ADR-0028 |
| Conocimiento de usuario o de proyecto | Documentos sin organización | Ampliar `documents` con propietario usuario/proyecto (migración) |
| Obsidian en Conocimiento | Interfaz y uso como fuente de recuperación | Ninguno técnico; decidir si se indexa o se consulta en vivo |
| Clasificación de tarea → modelo | Modelo por tipo de tarea (código, investigación) | Varios modelos instalados y benchmark local |
| Política de privacidad por petición | «Sensible → solo local» con nube activada | Nube no configurada hoy |
| Registro de herramientas | Esquema, permisos y ejecución genéricos | Necesario antes de Automations y Security Lab |
| Historial de ejecuciones de agentes | Usar o retirar `agent_runs` | Depende del registro de herramientas |
| Memoria | Hechos persistentes por usuario/proyecto, editables | Diseño de privacidad (qué se guarda y cómo se borra) |
| Agentes personales en Writing/Data Lab | Instrucciones del agente personal del proyecto | Bajo; siguiente iteración |
| Repositorios externos (ERP, OWASP auditor) | Adaptadores como herramientas de agente | Registro de herramientas |

## 8. Hoja de ruta

1. **Hecho en esta rama (ADR-0029):** atribución de uso por experiencia, agente y proyecto; Writing
   y Data Lab dentro de proyectos; Writing → Conocimiento; página de proyecto con Writing; uso por
   experiencia en Administración.
2. Agentes personales y de organización en Writing y Data Lab (mismo `AgentProfile`).
3. Registro de herramientas común (esquema, permiso, auditoría) migrando `documents`.
4. Conocimiento por proyecto/usuario y Obsidian como fuente.
5. Almacenamiento de archivos, tras la decisión NEEDS_HUMAN.
6. Model Arena y Prompt Studio sobre el gateway y la biblioteca existentes.
7. Automations, Security Lab y Research encima de 3–5.

## Decisiones pendientes

- **Tablas sin uso de la migración 2** (`embeddings`, `agent_runs`, `tasks`, `model_providers`): no se
  borran (no se destruyen datos ni esquema sin migración aprobada). Propuesta: usarlas cuando
  lleguen los puntos 3–7 o retirarlas con una migración explícita. NEEDS_HUMAN.
