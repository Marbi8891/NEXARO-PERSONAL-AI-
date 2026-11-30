# APEX — hoja de ruta

- **Actualizada:** 2026-11-30 · Auditoría: [AUDIT.md](AUDIT.md) · Arquitectura:
  [MASTER_ARCHITECTURE.md](MASTER_ARCHITECTURE.md) · Estado: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)

Prioridades: **P0** núcleo, **P1** APEX funcional, **P2** avanzado, **P3** futuro.
Estados: Not started, Planned, In progress, Implemented, Testing, Verified, Blocked.

## Criterio

La especificación pide unos 80 módulos. Se ordenan por dependencia y por valor sobre el equipo
real (CPU, modelos de ~3B). Se marca **Descartado** lo que duplica algo existente o no aporta en
una instalación personal; se puede reabrir con una DECISION REVIEW.

## Hitos

| Hito | Contenido | Prioridad | Depende de | Estado |
|---|---|---|---|---|
| A0 | Auditoría, arquitectura y hoja de ruta | P0 | — | Implemented |
| A1 | **Monitor de recursos**: el panel Operaciones ya mide CPU, memoria y disco; se añaden los modelos cargados en Ollama (`/api/ps`: tamaño, memoria de GPU, caducidad) y las generaciones en curso frente al límite | P0 | — | Implemented |
| A2 | **Concurrencia**: ya existe (`ConcurrencyGuard`, rechazo inmediato). Solo se revisa si las mediciones de A1 muestran que hace falta una espera corta en vez de rechazar | P1 | A1 | Planned |
| A3 | **Registro de modelos**: capacidades, contexto, local/nube y métricas observadas (latencia, errores) por modelo, de datos reales de uso | P0 | A1 | Implemented |
| A4 | **Router con políticas**: automático, solo local, rápido, calidad; decisión con candidatos y motivo | P1 | A2, A3 | Planned |
| A5 | **Tareas**: API y vista sobre la tabla `tasks` (o su sustituta), estados de la especificación, con el planificador existente generando los pasos | P1 | — | Planned |
| A6 | **Crítico opcional**: revisión estructurada (errores, requisitos que faltan, afirmaciones sin apoyo) de una respuesta a petición, con la comprobación de fidelidad del Natural Writing Engine | P1 | A4 | Planned |
| A7 | **Memoria explícita**: hechos que el usuario guarda, edita y borra; se envían solo si están activados | P1 | — | Planned |
| A8 | **Embeddings locales** en la tabla `embeddings` y búsqueda híbrida BM25 + vector, si un modelo de embeddings cabe en el equipo (VERIFY) | P2 | A3 | Planned |
| A9 | **Cadena de acción** (permiso, política, riesgo, aprobación, sandbox, auditoría) | P2 | — | **In progress** (ADR-0041): sandbox de código aprobado como servicio `nexaro-runner`; el resto de la cadena sigue NEEDS_HUMAN |
| A10 | Orquestador de agentes con ejecución real y herramientas | P2 | A5, A9 | Blocked |
| A11 | Consenso multimodelo a petición | P2 | A4, A6 | Planned |
| A12 | Feedback por respuesta y analítica | P2 | A3 | Planned |
| A13 | Control Center unificado (agrega A1-A12) | P2 | A1-A5 | Planned |

## Módulos de la especificación y su destino

| Módulo | Prioridad | Destino |
|---|---|---|
| AI Router, Adaptive Router | P1 | A4 (amplía `ai_gateway/router.py`) |
| Balance Loader, Load Balancer | P0 | Parcial: A1 completa la observación; la concurrencia existe (A2). Una réplica: sin balanceo entre nodos |
| Model Registry, Health Monitor | P0 | A3 |
| Model Fallback | — | Existe; A4 añade el motivo a la decisión |
| Benchmark Engine | P2 | Tras A3, con los casos de `AI_EVALUATION.md` |
| Token/Context Optimizer | P2 | Resumen de historial tras A4 |
| Cost Optimizer | — | Existe para nube; local mide recursos (A1) |
| Cache Manager | P3 | Respuestas de modelo no se cachean por privacidad |
| Reasoning, Planner | P1 | A5 (el planificador ya existe sin interfaz) |
| Reflection, Critic | P1 | A6 |
| Confidence, Fact Verification | P2 | Tras A6; sin fuentes no hay verificación |
| Consensus, Conflict Resolution | P2 | A11 |
| Decision Engine | — | **Descartado**: lo cubren router + crítico |
| Agent Registry | P1 | Existe como perfiles; ejecución en A10 |
| Multi-Agent Orchestrator | P2 | A10 |
| Task Manager | P1 | A5 |
| Workflow Engine / Builder | P3 | Tras A10 |
| Memory Engine (5 tipos) | P1 | A7 solo memoria explícita; episódica/semántica automáticas **descartadas** por privacidad |
| RAG | P2 | A8 |
| Knowledge Graph, Information Fusion, Source Reliability, Knowledge Update | P3 | Sin fuentes externas no aportan |
| Document Intelligence | P2 | DOCX y XLSX en Archivos; OCR P3 |
| Security Gateway, Permission, Policy, Risk, Approval, DLP, Action Engine, Sandbox | P2 | A9 |
| Prompt Injection Shield | P1 | Ampliar delimitación + detector por reglas en contenido recuperado |
| Privacy Controller | P2 | Retención por usuario |
| Audit Engine, Secrets | — | Existen |
| Code, Review, Debugging, Tests, Repository, Git, Terminal, DevOps, Browser | P2-P3 | Tras A9 (son acciones) |
| Natural Writing, Data Analyst, Learning | — | Existen |
| Translation, Summarization, Email, Presentation, Creative | P3 | Acciones de Writing, no motores separados |
| Vision, Voice | P3 | VERIFY qué modelos caben en CPU |
| Feedback | P2 | A12 |
| Performance Learning, Prompt Optimizer, Agent Evaluation, Failure Learning, A/B | P3 | Necesitan A12 y volumen de datos |
| Control Center | P2 | A13 |

## Riesgos

- **Rendimiento en CPU:** todo lo que hace varias llamadas al modelo por respuesta (A6, A10, A11)
  multiplica la espera. Se mide en A1-A3 antes de construirlo.
- **Superficie de ejecución:** A9 es la decisión de mayor impacto del proyecto.
- **Alcance:** la especificación invita a construir módulos vacíos; la regla «No crear interfaces
  vacías» manda sobre ella.
