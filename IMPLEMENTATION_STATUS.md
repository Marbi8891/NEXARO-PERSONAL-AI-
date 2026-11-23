# IMPLEMENTATION_STATUS — NEXARO Personal AI

Actualizado: 2026-11-30 sobre `main`. Única fuente del estado del producto (los módulos APEX
tienen el suyo en `docs/APEX/IMPLEMENTATION_STATUS.md`). Versiones anteriores en `docs/archive/`.

Estados: `IMPLEMENTED` (existe y tiene tests), `PARTIAL`, `IMPLEMENTED_UNVERIFIED` (solo con
dobles de prueba), `PLANNED`, `NOT_IMPLEMENTED`, `NOT_SUPPORTED` (descartado por diseño).
«Tests: Sí» significa tests automáticos en CI, no verificación en un despliegue concreto.

| ID | Categoría | Funcionalidad | Estado | Evidencia | Tests | Riesgo | Prioridad |
|---|---|---|---|---|---|---|---|
| CP-1 | Core | Monolito modular con reglas de import | IMPLEMENTED | `test_architecture.py` | Sí | Bajo | — |
| CP-2 | Core | Configuración por entorno | IMPLEMENTED | `settings.py`; compose pasa modo y límites (ADR-0040) | Sí | Bajo | — |
| BE-1 | Backend | API REST FastAPI (121 rutas) | IMPLEMENTED | `routers/` | Sí | Bajo | — |
| BE-2 | Backend | Versionado de API | PARTIAL | Solo `/api/v1/*` | Sí | Bajo | P3 |
| BE-3 | Backend | OpenAPI | IMPLEMENTED (desactivada en compose) | `API_DOCS=false` | — | Bajo | — |
| BE-4 | Backend | Health y readiness | IMPLEMENTED | `routers/health.py`, healthcheck de Docker | Sí | Bajo | — |
| BE-5 | Backend | Concurrencia (límites global y por usuario, 503) | IMPLEMENTED | `security/concurrency.py` | Sí | Bajo | — |
| FE-1 | Frontend | 29 vistas con API real, sin datos de prueba | IMPLEMENTED | `experiences.js:1-4` (regla) | E2E | Bajo | — |
| FE-3 | Frontend | Responsive | IMPLEMENTED | `browser.mjs` (390 px) | Chromium | Bajo | — |
| AI-1 | Proveedores | Ollama | IMPLEMENTED | `providers/ollama` | Sí | Bajo | — |
| AI-2 | Proveedores | Bedrock / SageMaker | IMPLEMENTED_UNVERIFIED | Solo dobles | Dobles | Bajo (aparcado) | — |
| AI-3 | Proveedores | Streaming, temperatura | IMPLEMENTED | `gateway.stream` | Sí | Bajo | — |
| AI-4 | Proveedores | Top-p | NOT_IMPLEMENTED | `schemas.py` | — | Bajo | P3 |
| AI-5 | Proveedores | Recuento de tokens y coste | IMPLEMENTED (tokens según el proveedor; coste solo en nube) | `usage.py`, `InferenceMetrics` | Sí | Bajo | — |
| AI-6 | Proveedores | Registro y gestión de modelos | IMPLEMENTED | `model_registry.py`, ADR-0033 | Sí | Bajo | — |
| RT-1 | Router | Clasificación de tarea → modelo instalado preferido | IMPLEMENTED | `ai_gateway/router.py` | Sí | Bajo | — |
| RT-2 | Router | Respaldo, reintentos, cortacircuitos | IMPLEMENTED | `gateway.py:260-420` | Sí | Bajo | — |
| RT-3 | Router | Privacidad (nube opt-in y presupuesto) | IMPLEMENTED | `gateway._denial` | Sí | Bajo | — |
| RT-4 | Router | Puntuación por latencia, capacidad o coste medidos | NOT_IMPLEMENTED | — | — | — | P1 |
| RT-5 | Router | Explicación de la decisión | PARTIAL (`routing.to_dict` en la respuesta; sin histórico) | `router.py` | Sí | Bajo | P1 |
| AG-1 | Agentes | Registro (integrados, personales, de organización) | IMPLEMENTED | `agents.py`, `custom_agents.py`, `org_agents.py` | Sí | Bajo | — |
| AG-2 | Agentes | Permisos de herramienta | IMPLEMENTED (1 herramienta) | `TOOL_PERMISSIONS` | Sí | Bajo | — |
| AG-3 | Agentes | Tool calling por el modelo | NOT_IMPLEMENTED en `main` | Solo en ramas sin fusionar (§1) | — | — | P3 |
| AG-4 | Agentes | Orquestador y memoria | NOT_IMPLEMENTED | `agent_runs` solo esquema | — | — | P3 |
| PL-1 | Planner | Plan determinista | PARTIAL | `reasoning/planner.py` | Sí | Bajo | P3 |
| RAG-1 | RAG | Subida TXT/MD/PDF, extracción | IMPLEMENTED | `documents.py`, `pdf.py` | Sí | Bajo | — |
| RAG-2 | RAG | DOCX, OCR | NOT_IMPLEMENTED | — | — | — | P2 |
| RAG-3 | RAG | Búsqueda léxica BM25 con citas | IMPLEMENTED | `documents.py:258-334` | Sí | Bajo | — |
| RAG-4 | RAG | Embeddings y búsqueda semántica | PLANNED | Tabla `embeddings` sin uso | — | — | **P2** |
| RAG-5 | RAG | Reranking | NOT_IMPLEMENTED | — | — | — | P2 |
| KM-1 | Conocimiento | Aislamiento por organización (RLS en PostgreSQL) | IMPLEMENTED | `test_postgres_schema.py` | Sí (CI) | Bajo | — |
| CE-1 | Consenso | Consensus Engine | NOT_IMPLEMENTED | Solo `docs/APEX` | — | — | P4 (aplazar) |
| BL-1 | Balance | Balance Loader | NOT_IMPLEMENTED | Solo `docs/APEX` | — | — | Descartar como módulo (§16) |
| SEC-1 | Seguridad IA | Delimitación de contenido no fiable (chat, documentos, adjuntos, Writing, Fábrica, Empleo) | IMPLEMENTED | `attachments.py`, `documents.py`, `career/assist.py` | Parcial | Bajo | P1 (suite propia) |
| SEC-2 | Seguridad IA | Guardia de temas internos | IMPLEMENTED (best-effort) | `guard.py` | Sí | Bajo | — |
| GOV-1 | Gobernanza | Política de nube y presupuesto | IMPLEMENTED | `policy.py` | Sí | Bajo | — |
| GOV-2 | Gobernanza | Lista de modelos permitidos/denegados, clasificación de datos | NOT_IMPLEMENTED | — | — | — | P6 |
| AUTH-1 | Autenticación | Sesiones, aprobación, bloqueo | IMPLEMENTED | `identity`, `auth.py` | Sí | Bajo | — |
| AUTHZ-1 | Autorización | RBAC por organización y scopes de API | IMPLEMENTED | `organizations`, `api_keys` | Sí | Bajo | — |
| DB-1 | Base de datos | SQLite WAL, migraciones con checksum | IMPLEMENTED | `database/` | Sí | Bajo | — |
| DB-2 | Base de datos | Acceso a PostgreSQL | PARTIAL (DDL validado; sin capa de acceso) | `ARCHITECTURE.md` | DDL | Bajo | — |
| OBS-1 | Observabilidad | Logs estructurados y métricas | PARTIAL | §4 | Sí | Bajo | P7 |
| TEST-1 | Testing | Suite automatizada (94 %) | IMPLEMENTED | §10 | — | Bajo | — |
| TEST-2 | Testing | Evaluación de IA en CI | NOT_IMPLEMENTED (manual) | `AI_EVALUATION.md` | Manual | Medio | P1 |
| OPS-1 | DevOps | CI completa (calidad, seguridad, Docker) | IMPLEMENTED | `ci.yml` | — | Bajo | — |
| OPS-2 | DevOps | Dependabot; releases y CD | PARTIAL (Dependabot sí; releases y CD no) | `.github/dependabot.yml` | — | Bajo | P2 |
| OPS-3 | DevOps | Copias de seguridad y restauración | IMPLEMENTED | `BACKUP_RESTORE.md`, `scripts/backup` | Sí | Bajo | — |
| DOC-1 | Documentación | README, arquitectura, API, seguridad, despliegue, ADR (40) | IMPLEMENTED (una fuente por tema; histórico en `docs/archive/`) | raíz y `docs/` | — | Bajo | — |
| DEP-1 | Despliegue | Docker Compose local (ThinkPad) | IMPLEMENTED | `compose.yaml`, `scripts/` | CI | Bajo | — |
| DEP-2 | Despliegue | AWS | PLANNED (Terraform no aplicado) | ADR-0006 | validate | Bajo | — |
| CAR-1 | Empleo | Perfil profesional, importar/exportar, pendientes de verificar | IMPLEMENTED | ADR-0037, `products/career/profile.py` | Sí | Bajo | — |
| CAR-2 | Empleo | Ofertas (texto o enlace con defensa SSRF), extracción con IA, encaje puntuado por código, seguimiento | IMPLEMENTED | ADR-0037/0038, `products/career/` | Sí + E2E | Bajo | — |
| CAR-3 | Empleo | Lectura de portales con JavaScript obligatorio (InfoJobs, LinkedIn) | NOT_SUPPORTED (por diseño: se pide pegar el texto) | ADR-0038 | Sí | — | — |
| AI-7 | Proveedores | Errores de IA con causa (modelo, timeout, memoria, Ollama) y log por intento | IMPLEMENTED | ADR-0039, `ai_gateway/errors.py` | Sí | Bajo | — |
| SEC-3 | Seguridad | CSRF en dos capas (ruta + filtro global) | IMPLEMENTED | ADR-0040, `test_csrf_coverage.py` | Sí | Bajo | — |
| FE-4 | Frontend | Accesibilidad verificada con axe | PARTIAL (`aria-*` en vistas; axe pendiente) | — | Parcial | Medio | P1 |
