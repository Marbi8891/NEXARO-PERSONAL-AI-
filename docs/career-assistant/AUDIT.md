# Career Assistant — Auditoría (Fase 0)

- **Fecha:** 2026-11-30
- **Base auditada:** `main` @ `4a58296` (merge del PR #46, `fix/account-menu`)
- **Línea base de tests:** `pytest tests` → **983 passed, 21 skipped** (los omitidos necesitan
  Docker o PostgreSQL reales). Sin fallos antes de empezar.
- **Alcance:** solo lectura. No se ha escrito código de producto. Esta fase termina aquí, a la
  espera de validación (ver §8).

---

## 1. Stack real (confirmado en el repositorio)

| Capa | Qué hay | Fuente |
|---|---|---|
| Arquitectura | Monolito modular `apps/api → products/* → packages/*`; reglas de import verificadas por `tests/unit/test_architecture.py` | ARCHITECTURE.md, ADR-0001 |
| Backend | FastAPI 0.160 / Starlette 1.10 / Uvicorn, Pydantic Settings | requirements/base.txt |
| Persistencia | `sqlite3` sin ORM, WAL, migraciones SQL versionadas con checksum (última: **0020_factory**), juego paralelo para PostgreSQL validado por `tests/integration/test_postgres_schema.py` | packages/nexaro_core/database |
| Frontend | HTML + CSS + ES Modules sin compilación, CSP estricta, DOM solo con `h()` (nunca `innerHTML`), colores solo en `tokens.css` | ADR-0007, ADR-0008 |
| IA | `ai_gateway` (políticas, respaldo, cortacircuitos, registro de uso); proveedores Ollama, Bedrock, SageMaker | ADR-0004, ADR-0016 |
| Modelo por defecto | `OLLAMA_MODEL=qwen2.5:3b`, **`OLLAMA_NUM_CTX=4096`** (constante) | .env.example |
| Dependencias Python | fastapi, starlette, uvicorn, httpx, pydantic-settings, **pypdf**. No hay `python-docx`, `reportlab`, `weasyprint` ni OCR | requirements/base.txt |

---

## 2. Piezas reutilizables y cómo se usarán

| Pieza | Dónde | Uso en Career Assistant |
|---|---|---|
| Sesión y usuario actual | `nexaro_api.deps` (`CurrentUser`, `Ctx`) | Todas las rutas. Propiedad por `owner_user_id`; lo ajeno responde 404, igual que Writing y Fábrica |
| Auditoría | `nexaro_core.audit` (append-only, redacta claves sensibles) | Registrar *acciones* (crear/borrar/exportar), nunca contenido del perfil ni de ofertas |
| Una llamada al modelo | `nexaro_api.assist.complete_once` | Extracción de la oferta, mapeo requisito→evidencia y redacción. Ya incluye guardia de temas, límite de generaciones abiertas, NEXARO Router, respaldo y registro de uso por `experience` |
| NEXARO Router | `ai_gateway.router` (`Task = coding \| writing \| reasoning \| general`) | Extracción y mapeo → `reasoning`; CV, carta y respuestas → `writing`; entrevista → `general`. **No hace falta añadir tareas nuevas** |
| Registro de modelos | `nexaro_api.model_registry` | Mostrar qué modelo respondió (ya lo devuelve `complete_once` en `model` y `routing`) |
| Patrón «la IA propone, la persona decide» | `products/factory/assist.py` + ADR-0036 | **Es el patrón a copiar:** formato de líneas fijo (no JSON, porque los modelos pequeños lo rompen), parseo con reglas, descartar y contar lo que no encaja, nada se guarda sin confirmación, cálculos en código |
| Delimitación de datos no fiables | `factory/assist.py` (`<encargo>…</encargo>`, escapado del cierre) | Mismo mecanismo con `<oferta>…</oferta>` y `<perfil>…</perfil>` |
| Writing | `products/writing/documents.py` (tipos `cv` y `cover_letter` **ya existen**, versiones, restaurar) | Destino editable del CV y de la carta generados: versionado y editor sin construir nada nuevo (ver §5, decisión D2) |
| Natural Writing Engine | `products/writing/naturalize.py` (ADR-0034) | Pulido opcional de la carta, siempre seguido del validador de veracidad |
| Almacenamiento común | `nexaro_core.files.service` (ADR-0030): cuota, deduplicación SHA-256, comprobación de contenido | Guardar ofertas en PDF/TXT y los exportados. **Hay que añadir DOCX** a `TYPES` (hoy no se acepta) |
| Lectura de PDF | `products/personal_ai/pdf.py` | Ofertas y CV en PDF. Ya limita tamaño, páginas y texto, rechaza cifrados y escaneados |
| Proyectos | `products/personal_ai/projects.py` | Opcional: ligar una candidatura a un proyecto, como hace la Fábrica |
| Catálogo de experiencias | `frontend/js/experiences.js` | Nueva entrada «Empleo» (categoría Trabajo). Regla del archivo: solo se lista si tiene API real |
| Vista lista + hoja | `frontend/js/views/factory.js`, `writing.js` | Plantilla de UI para la lista de candidaturas y la ficha |
| Exportación en el navegador | `writing.js` (`download()` con `Blob`) | MD y TXT ya resueltos sin backend |
| Plantilla de prompt existente | `catalogue/prompts.json` → «Asistente de candidaturas» | Se mantiene; Career Assistant no la sustituye |

---

## 3. Lo que NO existe y habrá que crear

1. Módulo `products/career/` (perfil, ofertas, candidaturas, match, generación, validador, calidad).
2. Router `apps/api/nexaro_api/routers/career.py` y esquemas Pydantic.
3. Migración **0021** en los dos dialectos (`sqlite/` y `postgresql/`), con triggers de propietario como en la 0020.
4. Lectura de DOCX (texto) — **sin dependencia nueva**: un DOCX es un ZIP; `zipfile` + `xml.etree` de la biblioteca estándar leen `word/document.xml`. Hay que acotar tamaño descomprimido y número de entradas (zip bomb) y no resolver entidades externas.
5. Escritura de DOCX — **sin dependencia nueva**: un DOCX mínimo (una columna, estilos de título y párrafo, sin tablas) son 4 archivos XML en un ZIP. Unas 120 líneas con `zipfile`.
6. PDF — **sin dependencia nueva**: vista previa HTML con hoja de estilos `@media print` y `window.print()` del navegador. Texto seleccionable y compatible con ATS. Ver decisión D3.
7. Descarga de URL con protección SSRF: no hay ningún cliente HTTP saliente en `products/` ni en `apps/` (solo el proveedor de Ollama). `httpx` ya está instalado.
8. Vista `frontend/js/views/career.js` y entrada en `experiences.js` / `router.js`.
9. Endpoint de importación para JobRadar (Fase 5) con un scope de clave de API nuevo (`career:import`), siguiendo ADR-0011.

---

## 4. Riesgos detectados

| # | Riesgo | Impacto | Mitigación propuesta |
|---|---|---|---|
| R1 | **`num_ctx=4096`.** Una oferta típica tiene entre 600 y 1500 tokens y el perfil completo puede superar los 2000. Junto con el prompt de sistema y la respuesta, no cabe en una sola llamada | Alto: respuestas truncadas (`truncated=True`) o requisitos ignorados en silencio | Trocear el trabajo: (1) extraer requisitos de la oferta; (2) mapear **por lotes de 5-8 requisitos**, enviando solo los elementos del perfil candidatos para ese lote (preselección por palabras clave en código). Nunca enviar el perfil entero. Comprobar `truncated` y reintentar el lote más pequeño |
| R2 | **Calidad de qwen2.5:3b** en extracción estructurada y redacción en español | Medio | Formato de líneas (patrón Fábrica) en lugar de JSON; validador determinista después; lo que no se parsea se descarta y se cuenta. Si hay un modelo mejor instalado, el Router lo elige |
| R3 | **Guardia de temas** (`guard.py`): bloquea textos que preguntan por servidores, Docker, bases de datos, arquitectura… referidos a NEXARO | Medio: una oferta tecnológica podría disparar un falso positivo | Pasar a `screened` **solo la instrucción del usuario**, nunca el texto de la oferta (así lo hace la Fábrica con el brief). Test con una oferta de DevOps |
| R4 | Latencia: el análisis completo serán 3-6 llamadas de 10-40 s cada una en local | Medio: el timeout del proveedor es 180 s por llamada; la petición HTTP total podría pasar de varios minutos | Fase 1: un endpoint por paso (extraer → mapear lote a lote desde el frontend, con progreso visible). Evita introducir ejecución en segundo plano. Las tablas `tasks`/`agent_runs` siguen siendo solo esquema y exigen organización (ADR-0036 ya lo descartó por eso) |
| R5 | Datos personales: el perfil incluye teléfono, email, dirección e historial laboral | Alto si salen del sistema | Solo modelo local por defecto. Si la ruta del gateway acaba en Bedrock/SageMaker, avisar antes y exigir confirmación por llamada. Nada de contenido en logs ni en auditoría |
| R6 | DOCX importados: zip bomb, XML con entidades | Medio | Límites de entradas y bytes descomprimidos; parser sin entidades externas (`xml.etree` no las resuelve; aun así, rechazar `<!DOCTYPE`) |
| R7 | Descarga por URL: SSRF y condiciones de uso de portales | Alto | Fase 5, con validación de IP tras resolver DNS, sin redirecciones a rangos privados, tamaño y tiempo máximos. Portales con sesión → «pega el texto» |
| R8 | Entrada por imagen | — | **UNKNOWN:** no hay OCR ni consta un modelo con visión instalado. Fuera de las fases 1-4 |
| R9 | Solapamiento con JobRadar (scoring, seguimiento, generación) | Medio: dos fuentes de verdad | ADR-0037 propone que NEXARO sea la fuente de verdad del perfil y de las candidaturas, y JobRadar solo envíe ofertas |

---

## 5. Decisiones de diseño para revisar

**D1 — Formato de las respuestas del modelo: líneas, no JSON.** El prompt original pedía «objeto
estructurado»; en este repo ya se comprobó (ADR-0036) que los modelos locales pequeños rompen el
JSON. Se usarán formatos de línea fijos, por ejemplo para el mapeo:

```
R3 | cumple | E2,S14 | Gestionó facturas de proveedor en SANDO
R4 | parcial | S7 | Excel de nivel intermedio; piden avanzado
R5 | no_cumple | - | Sin experiencia acreditada en nóminas
```

El código valida que `R3` existe en la oferta y que `E2`/`S14` existen en el perfil del usuario.
Lo que no valida se descarta y se informa.

**D2 — Dónde se edita el CV.** Opciones:

- A) Editor propio dentro de Career Assistant.
- B) **El CV estructurado se guarda en `career_documents` (con `source_id` por bloque) y, al
  aceptarlo, se renderiza a Markdown en un documento de Writing de tipo `cv`** (igual que la Fábrica
  crea su propuesta). La edición libre y las versiones las da Writing.
- Trade-off de B: una vez editado a mano en Writing, el validador ya no puede garantizar el texto.
  Mitigación: botón «Revisar veracidad» que vuelve a pasar el validador sobre el Markdown editado
  (nombres de empresas, fechas, títulos y herramientas contra el perfil).
- **Recomendación: B.** Evita duplicar un editor con versiones que ya existe.

**D3 — PDF.** Opciones: A) dependencia de servidor (`weasyprint` arrastra Pango/Cairo en la imagen
Docker; `reportlab` maqueta a mano); B) **impresión del navegador** desde una vista previa con CSS
de impresión. **Recomendación: B** (cero dependencias, texto real seleccionable, coherente con la
preferencia por APIs nativas). DOCX con `zipfile` en el servidor.

**D4 — Puntuación.** Calculada en código a partir del mapeo (pesos configurables en
`products/career/matching.py`, documentados). El modelo nunca escribe un número de puntuación.

**D5 — Sin agentes separados.** Funciones del módulo `products/career/` llamadas desde el router.
Diez agentes con un único modelo local no aportan nada y multiplican las llamadas.

**D6 — Interfaz.** Una sola experiencia **«Empleo»** (`#/career`) con lista de candidaturas a la
izquierda y ficha a la derecha (pestañas Oferta · Análisis · Documentos · Notas), más la vista
«Perfil profesional». Coherente con ADR-0026 (conversación primero): no se añade nada a la barra
lateral; se entra desde el lanzador de experiencias.

---

## 6. Esquema propuesto

Aprobado e implementado como migración 21
([`sqlite/0021_career.sql`](../../packages/nexaro_core/database/migrations/sqlite/0021_career.sql) y su par
PostgreSQL). Resumen:

| Tabla | Para qué |
|---|---|
| `career_profiles` | 1 por usuario: contacto (opcional), titular, resumen, preferencias, vehículo/carnet |
| `career_items` | **Una sola tabla** para experiencia, formación, certificación, competencia, idioma y proyecto, con columnas comunes y `details` JSON por tipo. Evita 6 tablas casi iguales y da a todo un `id` citable (`source_id`) |
| `career_offers` | Texto saneado de la oferta, fuente, URL, `sha256` (deduplicación), campos extraídos |
| `career_offer_requirements` | Un requisito por fila (`R1`, `R2`…), tipo obligatorio/valorable, categoría |
| `career_applications` | Candidatura: oferta, estado, fechas, salario, notas, próximo paso, documentos de Writing ligados |
| `career_matches` | Resultado por requisito (`cumple/parcial/no_cumple/sin_datos`, evidencias) + puntuación calculada + versión del algoritmo + modelo |
| `career_application_events` | Historial de estados |

Trade-off de `career_items` con `details` JSON: se pierden restricciones de columna por tipo
(p. ej. que un idioma tenga nivel MCER). Se compensan con `CHECK` sobre `kind` y validación
Pydantic por tipo. ADR-0036 descartó una tabla genérica para la Fábrica; aquí la diferencia es que
el validador de veracidad necesita **un único espacio de IDs** sobre todo el perfil.
**VERIFY** en la revisión.

---

## 7. Plan de fases ajustado al repositorio

| Fase | Contenido | Dependencias nuevas |
|---|---|---|
| 1 | Migración 0021; CRUD del perfil; oferta pegada → requisitos (IA propone, usuario confirma); mapeo por lotes; puntuación en código; candidatura en `analizada`; experiencia «Empleo» | Ninguna |
| 2 | Selección + redacción del CV con `source_id`; validador; guardado en Writing (`cv`); DOCX con `zipfile`; PDF por impresión; calidad (cobertura de palabras clave, fechas, longitud) | Ninguna |
| 3 | Carta y textos cortos (InfoJobs, LinkedIn, email) en Writing (`cover_letter`); respuestas de formulario; salario derivado de la oferta y del mínimo del perfil; estados y métricas | Ninguna |
| 4 | Preparación de entrevista y simulación en el chat con el contexto de la candidatura | Ninguna |
| 5 | Importar CV y ofertas DOCX; URL con protección SSRF; endpoint JobRadar con scope `career:import` | Ninguna (`httpx` ya está) |
| — | Imagen/OCR | **NEEDS_HUMAN** (modelo con visión u OCR) |

Cada fase: tests unitarios (parseo, validador, puntuación determinista), integración con el
gateway simulado (como `tests/integration` hace hoy), aislamiento entre usuarios
(`tests/security`) y paridad del esquema PostgreSQL.

---

## 8. Decisiones validadas (2026-11-30)

1. **ADR-0037** (relación con JobRadar y alcance) — estado *Propuesta*.
2. **D2:** el CV y la carta se editan en Writing.
3. **D3:** PDF por impresión del navegador, sin dependencia de servidor.
4. **`career_items` como tabla única** frente a una tabla por tipo.
5. Nombre de la experiencia en la interfaz: **«Empleo»** (`#/career`).

## 9. Qué no se ha podido verificar

- Comportamiento real de qwen2.5:3b con ofertas reales (no hay Ollama en este entorno): los
  tamaños de lote de R1 son una **ASSUMPTION** que hay que medir en el ThinkPad.
- Modelos instalados en tu máquina (afecta a lo que elegirá el Router).
- Tests que requieren Docker y PostgreSQL (21 omitidos en la línea base).
