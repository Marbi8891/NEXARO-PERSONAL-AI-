# ADR-TRAIN-001: Motor de datasets, entrenamiento y evaluación (NEXARO Training)

- **Estado:** Aceptada por el propietario el 2026-12-15 (D1–D5). El tamaño del modelo base (D2) se
  fija con la evaluación comparativa del incremento 2.
- **Fecha:** 2026-12-15
- **Relacionado:** ADR-0049 (NEXARO Router), ADR-0057 (valoración de respuestas), ADR-0058 (búsqueda
  híbrida), ADR-EAP-003 (numeración), ADR-TRAIN-002 (LinUCB), [`docs/training/AUDIT.md`](../training/AUDIT.md)

## Contexto

La auditoría del 2026-12-15 (solo lectura, `main` en `1252d3b4`) comprobó que NEXARO no tiene ninguna
capacidad de entrenamiento: ni `torch`, `transformers`, `peft` ni `trl`; ni datasets; ni registro de
versiones de modelos. Sí tiene piezas reutilizables: evaluación reproducible (`scripts/quality_eval.py`,
42 casos, código ejecutado en sandbox), un registro de modelos calculado en vivo (APEX A3), valoración
de respuestas (migración 0028) y un punto de entrada para calidad medida en el router
(`NEXARO_ROUTER_QUALITY_FILE`).

Restricciones verificadas:

- **Hardware de ejecución:** Intel i7-8565U (4 núcleos / 8 hilos), 31,8 GB, Intel UHD 620, sin GPU
  dedicada. QLoRA/bitsandbytes requieren CUDA: no son viables en local.
- **Producto comercial:** el modelo predeterminado `qwen2.5:3b` se publica con la *Qwen Research
  License* (no comercial). No puede ser la base de un modelo derivado que se comercialice.
- **Ollama no entrena:** los modelos se entrenan desde sus pesos originales (Transformers) y el
  resultado se importa en Ollama. Ollama acepta adaptadores *safetensors* de Llama, Mistral y Gemma; no
  de Qwen, que exige fusionar el adaptador y convertir a GGUF.

## Decisiones

### D1. Extensión del monolito con un único servicio nuevo, desactivado por defecto

- `packages/nexaro_training/` (en proceso, sin dependencias de ML): catálogo de fuentes, datasets
  (importación, normalización a `messages`, validación, SHA-256, duplicados, datos sensibles,
  cuarentena, split determinista por hash), registro de versiones y puertas de evaluación.
- API bajo `/api/admin/training/...` con el patrón existente (`AdminUser`, `validate_origin`,
  `record_event`).
- **Nunca se entrena dentro de un endpoint.** La API crea un trabajo `queued`; lo ejecuta el servicio
  `trainer` (perfil de Compose `training`, apagado por defecto), con límites de memoria/CPU, sin red y
  sin socket de Docker. Las dependencias de ML (`torch` CPU, `transformers`, `peft`, `trl`, `datasets`,
  `accelerate`) viven solo en su imagen; `requirements/base.txt` no cambia.
- Solo un administrador con sesión aprueba o publica. Ni las claves de API ni los agentes pueden
  hacerlo (mismo criterio que `routers/feedback.py`).

### D2. Modelo base: familia Qwen2.5 con licencia Apache 2.0

Se adopta **Qwen2.5 Instruct en sus tamaños con licencia Apache 2.0**:

| Tamaño | Uso | Paso a Ollama |
|---|---|---|
| 1.5B | Validar el pipeline completo en CPU (incremento 5) | Fusionar adaptador → GGUF (llama.cpp) → `ollama create` |
| 7B | Candidato de producción; entrenamiento con GPU | Igual |

Razón: licencia sin condiciones de marca ni de nombre (frente a Llama 3.2), misma familia que el
modelo predeterminado actual (comportamiento conocido en español y plantilla de chat ya probada) y un
tamaño pequeño entrenable en este equipo. El incremento 2 confirma con datos que el 1.5B/7B no queda
por debajo del `qwen2.5:3b` actual en las categorías críticas; si quedara, se revisa esta decisión.

Descartados como base: `qwen2.5:3b` (Qwen Research License, no comercial) y Llama 3.2 (válido, pero
obliga a nombrar el modelo «Llama-…» y a mostrar «Built with Llama»). Detalle y fuentes en
[`packages/nexaro_training/sources.json`](../../packages/nexaro_training/sources.json) (`base_models`).

### D3. Fuentes de referencia a la base de conocimiento (RAG), no al entrenamiento

ATT&CK, CWE, CAPEC, NVD y GitHub Advisory Database van a **NEXARO Knowledge** (recuperación con cita de
la fuente), no a los pesos del modelo.

Razón: un modelo de 1,5–7B memoriza mal datos exactos (la evaluación ya registró una máscara de red
inventada) y los datos de vulnerabilidades cambian a diario; con RAG la respuesta usa el dato vigente y
cita de dónde sale. Depende de la búsqueda híbrida (ADR-0058).

El fine-tuning se reserva para **comportamiento**: seguir las reglas del modo tutor, estilo en español,
negarse cuando corresponde, formato de llamadas a herramientas y uso correcto del contexto recuperado.
Las fuentes de documentación técnica aprobadas (Python, Rust, Docker, FastAPI) pueden aportar ejemplos
de formato y estilo, no hechos que memorizar.

### D4. La evaluación va antes que el pipeline de entrenamiento

Orden de incrementos revisado: 1 arquitectura y catálogo → **2 evaluación comparativa** → 3 Dataset
Manager → 4 validación, licencias y versionado → 5 pipeline de entrenamiento → 6 registro de modelos →
7 feedback y LinUCB → 8 integración con el router → 9 Training Center → 10 seguridad y release.
Razón: la evaluación confirma D2 y es la puerta de publicación; entrenar sin ella no permite saber si un
modelo es mejor.

### D5. Los datos de entrenamiento no van en git

Se guardan en un volumen `nexaro_training`. En el repositorio solo hay metadatos (catálogo de fuentes,
manifiestos de versión con hash). Las 9 áreas del prompt maestro (`01_GENERAL_AI` …
`09_METADATA`) son **etiquetas** del catálogo, no directorios vacíos.

## Trade-offs

- Un servicio más (`trainer`), pero apagado por defecto y sin red: no cambia el despliegue actual.
- Sin GPU local, el entrenamiento serio necesita GPU externa. Eso saca los datos del equipo y solo es
  compatible con Zero Data Retention si el dataset es público o sintético.
- D3 obliga a terminar la búsqueda híbrida (ADR-0058) antes de que las fuentes de referencia aporten valor.

## Consecuencias

- `requirements/base.txt`, el backend y Ollama no cambian en este incremento.
- Ninguna fuente o modelo entra en un entrenamiento si no está `approved` en el catálogo; un test lo
  impide (`tests/unit/test_training_sources.py`).
