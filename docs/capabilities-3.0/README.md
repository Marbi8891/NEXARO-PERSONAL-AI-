# NEXARO AI 3.0 — Ampliación de capacidades

- **Rama:** `feature/nexaro-capabilities-3.0` (desde `main` @ `4c25ce8`; integra `main` @ `1997e9b`)
- **Fecha:** 2026-12-13
- **Estado:** auditoría y roadmap entregados. **Fase 1 (Intelligence: valoración de respuestas)**,
  **fase 2 (Knowledge: búsqueda híbrida local)**, **P2.1 (BM25 rápido)** y **fase 3 (Workspaces:
  documentos de proyecto)** implementadas y verificadas, salvo lo marcado VERIFY. Fases 4-7
  propuestas, sin implementar.
- **Regla:** nada se describe como disponible si no está implementado, probado y documentado. Las
  marcas `UNKNOWN`, `ASSUMPTION`, `VERIFY` y `NEEDS_HUMAN` se usan tal cual.

Índice: [1 Auditoría](#1-auditoría) · [2 Matriz](#2-matriz-actual-frente-a-propuesta) ·
[3 Viabilidad](#3-viabilidad-técnica) · [4 Roadmap](#4-roadmap-priorizado) ·
[5 Arquitectura](#5-cambios-de-arquitectura) · [6 BD y API](#6-cambios-de-base-de-datos-y-api) ·
[7 Implementación](#7-informe-de-implementación-fase-1) · [8 Pruebas](#8-resultados-de-pruebas) ·
[9 Seguridad](#9-evaluación-de-seguridad) · [10 Ramas](#10-estrategia-de-ramas-y-dependencias) ·
[11 Decisiones pendientes](#11-decisiones-pendientes-needs_human)

---

## 1. Auditoría

**Método.** Lectura del código de `main` (`apps/api`, `packages`, `products`, `frontend`,
migraciones 1-23, `tests`, ADR 0001-0051, `docs/architecture/reserved-tables.md`,
`docs/APEX/*`, `IMPLEMENTATION_STATUS.md`) y ejecución de la batería completa.

**Línea base medida (antes de tocar nada):** `pytest` → **1430 passed, 24 skipped** (los skips
son Docker, PowerShell, Ollama real, PostgreSQL y extensión Rust: no disponibles en este entorno).

**Arquitectura confirmada.** Monolito modular Python/FastAPI; SQLite con migraciones SQL versionadas
y checksum (PostgreSQL con DDL paralelo validado en tests, no en ejecución); AI Gateway único
(`packages/ai_gateway`) con NEXARO Router, breaker, fallbacks y registro de uso; frontend en
HTML/CSS/JS ES Modules sin framework; Docker Compose con servicio ejecutor separado para agentes.
Nada en la petición justifica cambiar esta forma: **no se proponen servicios nuevos**.

Hallazgos que condicionan el roadmap:

| # | Hallazgo | Evidencia | Consecuencia |
|---|---|---|---|
| H1 | No existe ninguna señal de calidad de respuestas | sin `feedback` en el código | No se puede evaluar ninguna mejora posterior → **fase 1** |
| H2 | `messages` no guarda el modelo que respondió | `0007`, `service._save_answer` | Con el router por turno (ADR-0049) es imposible atribuir calidad → resuelto en fase 1 |
| H3 | `embeddings`, `tasks`, `agent_runs`, `model_providers` existen y **nadie las usa** | `reserved-tables.md`, grep | Base de Knowledge/Automations sin migraciones nuevas para las tablas; no duplicarlas |
| H4 | `agent_runs` exige agente **de organización** | `0002_platform.sql` | No sirve para agentes integrados/personales sin reconstruir la tabla → NEEDS_HUMAN |
| H5 | El gateway no expone embeddings | `ChatProvider` solo completa | Requisito previo de la fase 2 |
| H6 | Las ramas de memoria (`feature/nexaro-memory-*`) y consejo multi-IA (`feat/nexaro-multi-ai-council-1.0`) **no están en `main`** | `git ls-remote` | No se cuentan como implementadas; VERIFY su estado antes de la fase 2 para no duplicar |
| H7 | No hay retención de datos ni cuotas de uso por usuario/organización | grep `retention`, `quota` | Fase 4 |

## 2. Matriz actual frente a propuesta

Clasificación: **1** implementado y probado · **2** parcial · **3** diseñado, no implementado ·
**4** completamente nuevo.

### A. Workspaces

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Crear proyecto, instrucciones, conversaciones asociadas | 1 | ADR-0027, `projects.py`, `test_project_isolation.py` |
| Agente y modelo preferidos por proyecto | 1 | columnas `agent`, `model` |
| Documentos del proyecto | **1 (nuevo, fase 3)** | ADR-0059: `documents.project_id`; el chat del proyecto busca solo en ellos |
| Workspace de archivos del agente por proyecto | 1 | `agent_runtime/workspaces.py`, ADR-0051 |
| Compartir contexto / permisos de proyecto | 4 | hoy solo el propietario (decisión de ADR-0027) → NEEDS_HUMAN D3 |
| Historial de actividad del proyecto | 2 | eventos en `audit_events` (`project.*`), sin vista por proyecto |

### B. Agent Orchestrator

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Aprobación humana en servidor, uso único, digest | 1 | ADR-0050, `agent_approvals` (v23) |
| Ejecución aislada (sin red, uid propio) | 1 | ADR-0051, `executor.py` |
| Permisos de herramientas por agente (⊆ agente base) | 1 | `custom_agents.py`, test 403 |
| Descomposición de tareas | 2 | `reasoning/planner.py` determinista, sin ejecución |
| Multi-agente, delegación, dependencias, agregación | 4 | — |
| Estado, reintentos, historial de ejecución | 3 | `agent_runs` reservada, sin uso (H3, H4) |

### C. Knowledge

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Búsqueda léxica BM25 con citas `[n]` | 1 | ADR-0012, `documents.py`, `test_chat_documents.py` |
| Inyección indirecta neutralizada (Sentinel) | 1 | `build_context`, `NEXARO_SENTINEL.md` |
| Borrado de documentos | 1 | borrado lógico + fragmentos físicos |
| Embeddings / vectorial / híbrida | **1 (nuevo, fase 2)** | ADR-0058; activable con `EMBEDDING_MODEL` |
| Conocimiento de conversaciones (memoria) | 3 | ramas sin fusionar (H6) |
| Conocimiento de proyecto | **1 (nuevo, fase 3)** | ADR-0059 |
| Evaluación de recuperación | **1 (nuevo, fase 2)** | `scripts/eval_retrieval.py` (recall@k, MRR) |

### D. Automations

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Tareas | 3 | tabla `tasks` y permisos `tasks:*` sembrados, sin API (MVP pasos 15-16) |
| Programación, disparadores, flujos, condiciones, cancelación | 4 | — |
| Aprobación humana | 1 (reutilizable) | `agent_approvals` |

### E. Intelligence

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Latencia, TTFT, tokens, coste por petición | 1 | `model_usage`, ADR-0014/0029 |
| Clasificación de tarea y enrutado por turno | 1 | NEXARO Router, ADR-0049, `router_rules.json` |
| Registro y comparación técnica de modelos | 1 | APEX A3, `/api/admin/models/registry` |
| Evaluación offline de calidad de código | 1 | `scripts/eval`, `AI_EVALUATION.md` (Docker) |
| **Valoración de respuestas y calidad por modelo** | **1 (nuevo, fase 1)** | ADR-0057 |
| Aprender de valoraciones verificadas | 3 | decidido como proceso humano con umbral (ADR-0057); automático: no |

### F. Connect

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| Obsidian (solo lectura) | 1 | `obsidian/vault.py`, rate limit propio |
| Archivos locales / almacenamiento común | 1 | ADR-0030 |
| API propia con claves y scopes | 1 | `api_keys`, scopes `chat:write`, `conversations:read` |
| GitHub | 4 | (la fábrica genera proyectos, no se conecta a GitHub) |
| Webhooks entrantes/salientes | 4 | — |
| Permisos por integración | 2 | patrón existente (`can_read_vault`), no genérico |

### G. Governance

| Capacidad | Clase | Evidencia / nota |
|---|---|---|
| RBAC por organización y aislamiento | 1 | ADR-0005, `test_tenant_isolation.py` |
| Auditoría y eventos de seguridad | 1 | `audit_events`, vista de admin |
| Límites de frecuencia y concurrencia | 1 | `RateLimiter`, `ConcurrencyGuard` |
| Aprobación de herramientas | 1 | ADR-0050 |
| Cuotas de uso (tokens/día) por usuario u organización | 4 | (H7) |
| Retención de datos configurable | 4 | (H7) |
| Políticas por organización configurables | 2 | permisos fijos por rol; sin políticas editables |

## 3. Viabilidad técnica

Valor, coste y riesgo de cada bloque (1 bajo – 5 alto). **Reutilización** indica cuánto se apoya
en código existente.

| Bloque | Valor | Coste | Riesgo | Reutilización | Nota |
|---|---|---|---|---|---|
| E1 Valoración de respuestas | 4 | 1 | 1 | alta | Precondición para medir todo lo demás |
| C1 Búsqueda híbrida local | 5 | 3 | 2 | alta (tabla, troceado, BM25) | Fuerza bruta en SQLite viable con ≤ 100 docs/org; requiere modelo de embeddings |
| A1 Documentos de proyecto + actividad | 4 | 2 | 2 | alta | Columna nula `project_id` en `documents` |
| G1 Retención + cuotas | 3 | 2 | 3 | media | Borrado programado → necesita el planificador de D1 o un comando manual |
| D1 Tareas + planificador controlado | 4 | 4 | 4 | media (`tasks`) | Un único proceso planificador con *lease* en BD; nada sin aprobación |
| B1 Orquestador multi-paso | 4 | 5 | 5 | media (approvals, executor, planner) | Depende de D1 y de la decisión sobre `agent_runs` |
| F1 GitHub solo lectura + webhooks firmados | 3 | 3 | 4 | baja | Secretos en servidor; lista blanca de destinos |

**Lo que no se hace** (y por qué): base de datos vectorial externa (sin justificación con este
volumen), segundo router (el Router actual ya clasifica y mide), microservicios (el ejecutor ya está
separado por seguridad, no por moda), ajuste automático del router con valoraciones (ADR-0057).

## 4. Roadmap priorizado

Cada fase es una PR independiente, con su ADR, migración (si aplica), tests de fallo y
documentación. Ninguna se fusiona ni despliega sin autorización del propietario.

```
P1 Intelligence: valoración ──► P2 Knowledge híbrido ──► P3 Workspaces: conocimiento de proyecto
        │                                                         │
        └──────────────► P4 Governance: retención y cuotas ◄──────┘
                                   │
                          P5 Tareas + Automations (planificador)
                                   │
                    ┌──────────────┴──────────────┐
             P6 Orchestrator                P7 Connect (GitHub RO, webhooks)
```

| Fase | Alcance | Depende de | Criterios de aceptación |
|---|---|---|---|
| **P1 ✅** | Valoración de respuestas, `messages.model`, informe admin | — | Implementado: ver §7-§8 |
| **P2 ✅** | `Gateway.embed()` (Ollama `/api/embed`), vectores por fragmento al crear documento (en segundo plano, reintento), fusión BM25 + coseno con RRF, **degradación a BM25** si no hay modelo, conjunto de evaluación propio con recall@5 | P1 (señal), D1 modelo | recall@5 híbrido ≥ BM25 en el conjunto de evaluación; latencia de búsqueda p95 ≤ 150 ms con 100 docs; sin modelo de embeddings el chat funciona igual que hoy; vectores borrados con el documento (cascada probada); ningún vector sale de la máquina |
| **P2.1 ✅** | BM25 sin re-tokenizar en cada consulta: índice invertido en memoria por organización (misma invalidación que la matriz de vectores) o FTS5 de SQLite | P2 | Peor caso (24 000 fragmentos) p95 ≤ 150 ms; mismos resultados que el BM25 actual en `test_documents.py` |
| **P3 ✅** | `documents.project_id` nullable; subir documentos a un proyecto; el chat del proyecto consulta los suyos; vista de actividad del proyecto desde `audit_events` | P2 | Un documento de proyecto no aparece en otro proyecto ni en la organización; 404 indistinguible; borrar el proyecto conserva o borra documentos según D3 |
| **P4** | Retención (borrado de conversaciones > N días, opt-in por usuario; retención de auditoría configurable por admin) y cuota diaria de tokens por usuario desde `model_usage` | P1 | Cuota superada → 429 con mensaje claro y evento auditado; la purga es idempotente, se audita y respeta copias de seguridad; nada se borra con la opción desactivada |
| **P5** | API de `tasks` (+ `project_id`), planificador en proceso con *lease* en BD, disparadores por hora y por evento interno, cancelación, registro de ejecuciones, reintentos con backoff y límite | P4 | Dos réplicas no ejecutan la misma tarea (test de *lease*); una tarea cancelada no vuelve a correr; ninguna acción con herramientas sin aprobación consumida (ADR-0050); límites de ejecuciones por usuario |
| **P6** | Plan → pasos con dependencias → agente por paso → aprobación por herramienta → agregación; historial por ejecución | P5, D2 | Un agente nunca obtiene un permiso que su perfil no tenga aunque otro agente lo pida (test explícito); un paso fallido no ejecuta dependientes; todo el ciclo queda en el historial |
| **P7** | GitHub solo lectura (token en servidor, scopes mínimos), webhooks salientes firmados HMAC con lista blanca y entrantes autenticados que disparan automatizaciones | P5 | Sin configuración explícita no sale ninguna petición; secretos nunca en frontend ni en logs; firma inválida → 401 auditado |

## 5. Cambios de arquitectura

Ninguno estructural. La fase 1 añade un módulo de producto (`products/personal_ai/feedback.py`) y
un router HTTP (`apps/api/nexaro_api/routers/feedback.py`) siguiendo el patrón existente
(servicio sin HTTP + router fino + auditoría). Sin dependencias nuevas.

La fase 2 añade `products/personal_ai/knowledge.py` (índice semántico, fusión, evaluación),
`Gateway.embed` y `OllamaProvider.embed` (sin cliente HTTP nuevo), el router
`apps/api/nexaro_api/routers/knowledge.py` y la pestaña «Conocimiento» del Control Center.
**Dependencia nueva: numpy 2.5.5** (justificación y alternativas en ADR-0058). Sin servicios
nuevos y sin migraciones: usa la tabla `embeddings` reservada.

## 6. Cambios de base de datos y API

**Migración 26 `message_feedback`** (SQLite y PostgreSQL): ver ADR-0057. Solo añade una columna
nula y una tabla; no reescribe datos. `tests/integration/test_upgrade_paths.py` actualiza desde
todas las versiones anteriores sin pérdida.

| Método | Ruta | Acceso | Respuesta |
|---|---|---|---|
| PUT | `/api/messages/{id}/feedback` | sesión + Origin | 200 `{feedback}` · 404 ajena/no respuesta · 422 inválida |
| DELETE | `/api/messages/{id}/feedback` | sesión + Origin | 204 (idempotente) · 404 |
| GET | `/api/admin/intelligence/feedback?days=` | admin | 200 agregado · 403 · 422 ventana |
| — | `GET /api/conversations/{id}` | sin cambios de acceso | cada mensaje añade `model` y `feedback` |
| — | `POST /api/chat/stream` (SSE `done`) | sin cambios de acceso | añade `message_id` |

**Fase 2 (ADR-0058):** sin migración (usa `embeddings`). API:

| Método | Ruta | Acceso | Respuesta |
|---|---|---|---|
| GET | `/api/organizations/{org}/documents/search` | sin cambios | añade `mode` (`hybrid`/`lexical`) |
| GET | `/api/admin/knowledge/status` | admin | recuentos del índice |
| POST | `/api/admin/knowledge/reindex` | admin + Origin | 202 · 409 sin `EMBEDDING_MODEL` |

Configuración nueva: `EMBEDDING_MODEL` (vacía por defecto).

## 7. Informe de implementación (fases 1 y 2)

| Archivo | Cambio |
|---|---|
| `packages/nexaro_core/database/migrations/{sqlite,postgresql}/0026_message_feedback.sql` | columna + tabla + triggers |
| `packages/nexaro_core/database/migrations.py` | registra la 26 |
| `products/personal_ai/feedback.py` | valorar, quitar, informe (2 consultas, sin N+1) |
| `products/personal_ai/service.py` | guarda el modelo servido; guarda antes de `done` y devuelve `message_id`; conversación con `model` y `feedback` en una consulta |
| `apps/api/nexaro_api/routers/feedback.py`, `schemas.py`, `main.py` | API |
| `frontend/js/views/chat.js`, `api.js`, `components/icons.js`, `css/studio.css` | botones de valoración y motivos |
| `frontend/js/views/control.js` | pestaña «Calidad» en Control Center → IA y modelos (admin) |
| Migración 27, `documents.py`, `lexical.py`, `knowledge.py`, `service.py`, routers `documents.py` y `projects.py`, `views/projects.js` | **fase 3**: documentos de proyecto, búsqueda acotada en las dos vías, tarjeta y «Añadir al conocimiento» |
| `products/personal_ai/lexical.py` | **P2.1**: índice invertido BM25 en memoria y versión por organización |
| `products/personal_ai/knowledge.py` | **fase 2**: índice, fusión RRF, indexado en segundo plano, estado, evaluación |
| `packages/ai_gateway/gateway.py`, `providers/ollama/provider.py` | **fase 2**: `embed` (solo local) |
| `apps/api/nexaro_api/routers/knowledge.py`, `documents.py`, `main.py`; `settings.py`; `.env.example` | **fase 2**: API, indexado al subir, `EMBEDDING_MODEL` |
| `frontend/js/views/control.js`, `api.js` | **fase 2**: pestaña «Conocimiento» |
| `scripts/eval_retrieval.py` | **fase 2**: recall@k y MRR, BM25 frente a híbrida |
| `requirements/base.txt` | **fase 2**: `numpy==2.5.5` |
| `tests/…` | ver §8 |
| `docs/decisions/0057-response-feedback.md`, `API.md`, `CHANGELOG.md`, este documento | documentación |

## 8. Resultados de pruebas

Tras integrar `main` @ `1997e9b` (Control Center + NEXARO IAM) y con las fases 1 y 2, 2026-12-13:

| Comprobación | Resultado |
|---|---|
| `pytest` completo | **1720 passed, 40 skipped, 0 fallos** (fase 2: +23; P2.1: +11; fase 3: +8; los 16 skips nuevos vienen de `main`: Windows/Tailscale) |
| `ruff check` / `ruff format --check` / `mypy` | OK (167 archivos) |
| Fase 3 | `test_project_documents.py` (8); pruebas de mutación del acotado en servicio, BM25 y vectores: detectadas; E2E 72 OK |
| E2E frontend (jsdom, API real, modelo falso) | **70 OK** (comprobaciones de Calidad y Conocimiento incluidas) |
| Fase 2: unitarias / integración | `test_knowledge.py` (15) · `test_knowledge_api.py` (8) |
| Fase 2: script de evaluación | probado de punta a punta por HTTP contra un Ollama falso: BM25 recall@3 = 0,333, híbrida = 1,0 en el conjunto sintético |
| Rendimiento (tras P2.1) | BM25 p95: 30 → 0,7 ms (realista) y 1878 → 17 ms (peor caso, 24 000 fragmentos); híbrida p95 = 35 ms en el peor caso. Índice: 5,8 MB y 1,8 s para construirlo una vez por cambio, en segundo plano |
| P2.1: paridad | `test_lexical_index.py`: resultados idénticos a la referencia en 6 corpus aleatorios × 45 consultas × 3 límites; prueba de mutación detectada |
| Fase 2: Docker | ruedas de numpy 2.5.5 para cp312 x86_64 y aarch64 verificadas (`pip download`) |
| Navegador real (Chromium, `BROWSER=1`) | **todo OK**, incluido «copiar mensaje» con el selector original |
| Pruebas nuevas | unitarias (11), integración/API (14), aislamiento (2) + inventario de rutas |
| Migración | `test_upgrade_paths.py` (todas las versiones → 26), `test_conversation_isolation.py` (v7 → 26) |
| Escenarios de fallo probados | ajena, mensaje de usuario, inexistente, sin sesión, sin Origin, Origin ajeno, valor inválido, motivo con «up», texto libre, campos extra, ventana fuera de rango, INSERT directo saltándose el servicio, cambio de autor, cascada, dos pulsaciones seguidas (orden de envío) |
| **No verificado** | `test_postgres_schema.py` (sin `pgserver` en Python 3.13) · `make up && make smoke` (sin Docker) · Ollama real y `bge-m3` · recall con tus documentos. **VERIFY** en el equipo del propietario |

Dos defectos encontrados y corregidos al integrar:

1. Los botones de valoración compartían la clase `message-copy`, y el escenario de Chromium
   pulsaba «no útil» creyendo que era «copiar». Ese fallo lo aisló el propietario en #168. Ahora
   tienen la clase propia `message-rate`, y #168 ya no es necesaria (es inocua si se fusiona).
2. Si se pulsaba «no útil» y enseguida un motivo, salían dos PUT simultáneos. El servidor podía
   procesarlos en otro orden y quedarse sin el motivo. Ahora los envíos de cada respuesta van en
   cola y gana siempre la última pulsación.

**Inestabilidad que ya existe en `main`:** en este entorno de 2 núcleos, el E2E de `main` sin
cambios falla de forma intermitente en «¿Has olvidado tu contraseña?» y «primeros fragmentos»
(timeout de 5 s del helper `until`). Con esta rama ocurre lo mismo y en los mismos pasos. Falla
sobre todo con ejecuciones seguidas; **con ~45 s entre ejecuciones pasa entero** (72 OK).
UNKNOWN: la causa (posible límite por tiempo real en la recuperación de contraseña).

Docker: ninguna fase cambia `Dockerfile` ni `compose.yaml`. La fase 2 añade numpy a
`requirements/base.txt`, que la imagen ya instala. Compatible por construcción; **no ejecutado**
aquí (VERIFY con `make up`).

## 9. Evaluación de seguridad

| Riesgo | Control | Prueba |
|---|---|---|
| Valorar mensajes ajenos (IDOR) | propiedad en servicio **y** trigger; 404 indistinguible | `test_feedback_isolation.py`, unitaria con INSERT directo |
| CSRF | `validate_origin` en PUT/DELETE | `test_feedback_requires_session_and_same_origin` |
| Fuga de contenido por el informe | agregado sin contenido ni usuarios | test busca textos y emails en la respuesta |
| Datos personales en auditoría | solo acción + id | `test_audit_records_the_action_but_not_the_opinion` |
| Almacenar texto del usuario | motivo cerrado; `extra="forbid"` | tests 422 |
| Envenenar el router con valoraciones | no hay aprendizaje automático; umbral `MIN_SAMPLE` | ADR-0057 |
| Duplicar respuestas al cancelar | guardado sin punto de cancelación + bandera | test de recuento |
| Retención | cascada al borrar mensaje/conversación | tests de cascada |
| **F2** Documentos enviados fuera | embeddings solo con proveedores locales; nube → BM25 | `Gateway.embed` sin `embed` en Bedrock; ADR-0058 |
| **F2** Fuga entre organizaciones por vectores | matriz por organización, FK compuesta (fragmento, organización) | `test_vectors_never_cross_organizations`, `test_hybrid_search_does_not_leak…`, restricción de tabla |
| **F2** Vectores huérfanos tras borrar | cascada + invalidación de caché por versión | `test_deleting_a_document_removes_vectors…` |
| **F2** Saturar la CPU reindexando | un indexado a la vez; solo admin con Origin; auditado | `test_knowledge_admin_requires_admin_and_origin` |
| **F2** Inyección indirecta desde fragmentos semánticos | mismos delimitadores y Sentinel que BM25 (`build_context`) | sin cambios en `build_context` |
| **F2** Fallo de Ollama deja sin búsqueda | degradación a BM25 en consulta e indexado | tests de caída |
| **F3** Subir a un proyecto ajeno o de otra organización | comprobación en la API (404 indistinguible) **y** trigger | `test_foreign_missing_or_other_org_projects…`, `test_database_enforces…` |
| **F3** Proyecto que filtra documentos tras perder la membresía | el detalle devuelve `documents: null`; el chat ya exigía permiso en cada mensaje | `test_project_detail_hides_documents…` |
| **F3** Expectativa de privacidad | la tarjeta avisa de que los ven los miembros de la organización; documentos privados = NEEDS_HUMAN | ADR-0059 |
| **P2.1** Resultados obsoletos o de documentos borrados | versión monotónica (creados, borrados); el índice se reconstruye tras cada cambio | `test_version_changes_even_when_sqlite_reuses_rowids`, `test_vector_cache_is_not_fooled…` |

Sin transmisión externa, sin secretos nuevos, sin AWS. Riesgo residual: un usuario puede inflar las
valoraciones de sus propias conversaciones; el informe es orientativo y se presenta como tal.

## 10. Estrategia de ramas y dependencias

- Rama `feature/nexaro-capabilities-3.0`: sale de `main` @ `4c25ce8` y lleva `main` @ `1997e9b`
  integrado con un merge (sin reescribir historial, para no romper la PR apilada #168).
- **NEXARO STUDIO 2.0** está en `feature/nexaro-studio-2.0`. Su base es `main` @ `4c25ce8`, la
  anterior a Control Center e IAM, así que ya choca con `main` en `security.js`, `table.js`,
  `studio.css`, `chat.js` y capturas, con independencia de esta rama.
- **Choque de ADR:** Studio 2.0 usa `0056-nexaro-studio-2.md`, y en `main` el 0056 es IAM. Al
  fusionarla hay que renumerarlo (VERIFY). Esta rama usa el **0057** para no sumar otro choque.
- Solapes de esta rama con Studio 2.0: `chat.js` (función `addFeedback`, dos líneas en
  `addMessage` y en `done`) y `studio.css` (selectores `.message-rate` junto a `.message-copy` y
  estilos de motivos).
- **Contrato para Studio 2.0:** si reescribe el chat, solo tiene que (a) leer `message_id` del
  evento `done` y `feedback` de cada mensaje en `GET /api/conversations/{id}`, y (b) llamar a
  `PUT/DELETE /api/messages/{id}/feedback`. El backend no depende del frontend.
- Orden de fusión recomendado: primero Studio 2.0 (rebasada sobre `main`) y después esta rama,
  reaplicando `addFeedback` y los selectores `.message-rate` (≈ 80 líneas).

## 11. Decisiones pendientes (NEEDS_HUMAN)

| Id | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D1 | Modelo de embeddings local para P2 | A `nomic-embed-text` · B `bge-m3` · C `mxbai-embed-large` | **Resuelta como configuración** (ADR-0058): `EMBEDDING_MODEL` vacío por defecto y `bge-m3` recomendado. Falta VERIFY en el ThinkPad con `scripts/eval_retrieval.py` |
| D2 | `agent_runs` para P6 | A reconstruir la tabla para admitir agentes integrados/personales · B tabla nueva `orchestration_runs` y dejar `agent_runs` para agentes de organización | **A** (evita duplicar), con migración probada desde todas las versiones |
| D3 | Proyectos compartidos / documentos de proyecto privados | A personales con documentos de la organización (hecho, ADR-0059) · B documentos de proyecto privados · C proyectos de organización con permisos | **A** hasta que haya un segundo usuario real. B o C: NEEDS_HUMAN |
| D4 | Siguiente fase | P3.1 actividad del proyecto · P4 Governance (retención y cuotas) · P5 Tareas | **P4**: retención y cuotas protegen los datos y la CPU antes de añadir automatizaciones (P5) |
