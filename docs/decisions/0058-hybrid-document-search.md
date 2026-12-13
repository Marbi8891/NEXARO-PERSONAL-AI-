# ADR-0058: Búsqueda híbrida local en documentos (NEXARO Knowledge, fase 2)

- **Estado:** Propuesta (PR draft pendiente de revisión)
- **Fecha:** 2026-12-13
- **Rama:** `feature/nexaro-capabilities-3.0`
- **Relacionado:** ADR-0012 (búsqueda léxica BM25), ADR-0057 (valoración de respuestas),
  `docs/architecture/reserved-tables.md` (`embeddings`), `docs/capabilities-3.0/README.md` (P2)

## Contexto

La búsqueda en documentos es BM25 (ADR-0012). Solo encuentra fragmentos que comparten palabras con
la pregunta: «automóvil» no encuentra «coche» y «garantía» no encuentra «fianza». La tabla
`embeddings` existe desde la migración 2 sin usar, y el propietario eligió RAG híbrido BM25 +
embeddings el 18-nov-2026. Requisitos de la petición 3.0: local-first, sin base de datos vectorial
externa salvo justificación, reutilizar BM25 y ninguna transmisión externa sin configuración
explícita.

## Opciones

**Dónde buscar los vectores**

| | Opción | Ventaja | Problema |
|---|---|---|---|
| A | Base de datos vectorial (Qdrant, Chroma) | Escala a millones | Un servicio más, sin necesidad con ≤ 20 000 fragmentos por organización |
| B | Extensión `sqlite-vec` | Dentro de SQLite | Binario nativo por plataforma (Windows, ARM64 de OCI), sin equivalente en la ruta PostgreSQL |
| C | Python puro | Sin dependencias | ≈ 20 M multiplicaciones por consulta en el peor caso: segundos |
| **D** | **numpy sobre la tabla `embeddings` con la matriz en memoria por organización** | Milisegundos; ruedas para x86_64 y ARM64; sin servicio ni migración | Una dependencia (numpy, ~17 MB). Memoria: hasta ~80 MB por organización en el peor caso |

**Cómo combinar BM25 y semántica**

| | Opción | Decisión |
|---|---|---|
| 1 | Suma ponderada de puntuaciones | Descartada: escalas distintas, y el peso habría que calibrarlo |
| 2 | **Reciprocal Rank Fusion (k = 60)** | **Elegida**: solo usa posiciones, no necesita calibración y es estándar |
| 3 | Solo semántica | Descartada: pierde coincidencias exactas (nombres, códigos, cifras) |

**Modelo de embeddings** (D1 del roadmap)

| | Opción | Nota |
|---|---|---|
| A | `nomic-embed-text` | Ligero; fuerte en inglés |
| **B** | **`bge-m3`** | Multilingüe y mejor en español. Más pesado (~1,2 GB) |
| C | `mxbai-embed-large` | Intermedio |

## Decisión

**D + RRF; el modelo es configuración (`EMBEDDING_MODEL`), vacía por defecto.**

- **Sin cambios de esquema.** Usa la tabla `embeddings` con un vector por (fragmento, modelo),
  float32 normalizado (coseno = producto escalar). Borrar el documento borra sus vectores en
  cascada.
- **Gateway.** `Gateway.embed()` solo existe en proveedores locales (hoy Ollama `/api/embed`). Con
  un proveedor de nube se lanza `ModelNotAvailableError` y la búsqueda es BM25: **el texto de los
  documentos nunca sale de la máquina por esta vía**. No hay un segundo cliente HTTP.
- **Indexado.** Se hace en segundo plano tras crear el documento (`BackgroundTasks`) y uno a la vez
  (cerrojo), porque el modelo comparte CPU con el chat. Es idempotente (`INSERT OR IGNORE`). Si
  falla, los fragmentos quedan pendientes y se indexan desde Control Center → IA y modelos →
  Conocimiento → «Indexar lo pendiente».
- **Consulta.** Se calcula el vector de la pregunta con un tiempo máximo de 15 s. Se combinan por
  RRF los 40 primeros de BM25 y los 40 primeros por coseno (similitud ≥ 0,2). Aplica en el chat
  con documentos, en `/documents/search` (que devuelve `mode`) y en `/documents/ask`.
- **Degradación.** Si falta el modelo, Ollama está caído, no hay vectores o el modelo ha cambiado
  (otra dimensión), el resultado es **exactamente** el BM25 anterior.
- **Modelo.** Recomendado `bge-m3`, pero en código no hay ninguno fijado. **ASSUMPTION:** el
  propietario respondió «continúa» sin elegir. Al ser configuración reversible y desactivada por
  defecto, el impacto es bajo, así que lo he decidido y lo documento aquí.
- **Evaluación.** `scripts/eval_retrieval.py` mide recall@k y MRR de BM25 frente a híbrida sobre
  documentos y preguntas propias, y devuelve código 1 si la híbrida es peor.

## Mediciones (este entorno: 2 núcleos, sin GPU, vectores de 1024 dimensiones)

| Escenario | Fragmentos | BM25 p95 | Híbrida p95 | Parte vectorial (caché) | 1.ª consulta (carga de matriz) |
|---|---|---|---|---|---|
| 100 documentos de ~2 fragmentos | 400 | 33 ms | 33 ms | 0,1 ms | 40 ms |
| Peor caso: 100 documentos × 200 000 caracteres | 24 247 | 2003 ms | 2046 ms | 13,4 ms | 1962 ms |

**Lectura:** la parte semántica cuesta poco (0,1-13 ms). El coste lo pone el BM25 existente, que
tokeniza todos los fragmentos de la organización en cada consulta. **Resuelto en P2.1** (addendum).

## Addendum P2.1 (2026-12-13): BM25 con índice invertido en memoria

**Contexto.** Las mediciones de arriba mostraron que el cuello de botella era el BM25 existente:
tokenizaba todos los fragmentos de la organización en cada consulta.

| | Opción | Ventaja | Problema |
|---|---|---|---|
| A | FTS5 de SQLite | Índice en disco, nativo | Otra tokenización (raíz de 6 letras, palabras vacías): cambiaría los resultados; migración y sin equivalente en la ruta PostgreSQL |
| **B** | **Índice invertido en memoria por organización (`products/personal_ai/lexical.py`)** | Mismos resultados exactos; sin migración; numpy ya es dependencia | Memoria por organización; reconstrucción completa tras cada cambio |

**Decisión: B.**

- Tokeniza una vez por versión de la organización. La consulta recorre solo las listas de los
  términos que contiene, vectorizadas con numpy.
- **Paridad exacta con `documents.search`**, que se conserva como referencia: misma fórmula en el
  mismo orden de operaciones, mismo redondeo y mismo desempate.
- Tras subir o borrar un documento, el índice se reconstruye en segundo plano
  (`Knowledge.refresh`) para que no lo pague la primera consulta.
- **Corrección de la caché de vectores de la fase 2.** La clave `(COUNT, MAX(rowid))` fallaba en un
  caso: si se borra el último documento y se sube otro del mismo tamaño, SQLite reutiliza los
  rowid y la caché queda obsoleta. La versión pasa a ser (documentos creados, documentos
  borrados) de la organización. Los dos números solo crecen, porque el borrado es lógico. Las dos
  cachés usan esta versión, más el número de vectores en la de vectores.

**Mediciones** (mismo entorno y benchmark; 40 consultas comparadas además con la referencia):

| Escenario | Fragmentos | BM25 antes p95 | BM25 índice p95 | Híbrida p95 | Construir índice (una vez por cambio) |
|---|---|---|---|---|---|
| Realista | 400 | 30 ms | 0,7 ms | 0,8 ms | 35 ms |
| Peor caso | 24 247 | 1878 ms | 17,3 ms | 34,8 ms | 1772 ms |

Memoria del índice en el peor caso: 5,8 MB retenidos y 31 MB de pico al construirlo (vocabulario
sintético de 5000 palabras). **ASSUMPTION:** con texto real hay más términos distintos; se estima
que se queda por debajo de 20 MB retenidos. VERIFY con documentos reales.

**Criterio de aceptación de P2.1 cumplido:** peor caso p95 ≤ 150 ms (17 ms BM25, 35 ms híbrida) y
mismos resultados que el BM25 actual. `tests/unit/test_lexical_index.py` lo comprueba con 6
corpus aleatorios, 45 consultas y tres límites cada uno. La prueba de mutación (k1 × 1,0001) hace
fallar las 6.

## Trade-offs y consecuencias

- `+` Encuentra por significado sin enviar nada fuera; con la búsqueda desactivada no cambia
  nada.
- `+` Sin servicios ni migraciones nuevos; pasar a pgvector más adelante solo afecta a
  `Knowledge._semantic`.
- `−` Dependencia nueva: numpy (justificada por rendimiento; ver opciones).
- `−` Memoria: la matriz de cada organización vive en el proceso. Se guardan como máximo 8
  organizaciones (LRU), con un peor caso de ~80 MB cada una.
- `−` Cambiar de modelo obliga a reindexar todo; los vectores del modelo anterior se ignoran pero
  no se borran (aparecen como `other_model_vectors`).
- `−` La puntuación `score` de `/search` cambia de significado en modo híbrido (RRF en lugar de
  BM25). El campo `mode` lo indica.

## Verificación

- `tests/unit/test_knowledge.py` (15). Cubre BM25 exacto sin índice, indexado idempotente con
  vectores normalizados, sinónimos que BM25 no encuentra, caída de Ollama al consultar y al
  indexar, organizaciones sin indexar, aislamiento entre organizaciones, borrado e invalidación
  de la caché, modelo o dimensión distintos, restricciones de la tabla, proveedor Ollama
  (lote, 404, número de vectores) y métricas de evaluación.
- `tests/integration/test_knowledge_api.py` (8). Cubre indexado al subir, `/search` y `/ask`
  híbridos, chat con documentos, comportamiento sin índice, caída de Ollama, reindexado auditado,
  acceso solo de administradores con `Origin` y fugas entre organizaciones.
- E2E: pestaña Conocimiento sin `EMBEDDING_MODEL` (BM25 y botón desactivado).
- `scripts/eval_retrieval.py` probado de punta a punta por HTTP contra un servidor Ollama falso.
- **VERIFY:** no se ha probado con Ollama real ni con `bge-m3` (sin Ollama en este entorno), ni la
  latencia del vector de consulta en CPU. Para hacerlo: `ollama pull bge-m3`,
  `EMBEDDING_MODEL=bge-m3`, «Indexar lo pendiente» y `scripts/eval_retrieval.py` con 20-30
  preguntas reales.
