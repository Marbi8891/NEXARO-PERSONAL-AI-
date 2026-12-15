# ADR-TRAIN-001: Motor de datasets, entrenamiento y evaluación (NEXARO Training)

- **Estado:** Aceptada por el propietario el 2026-12-15 en D1, D3, D4 y D5. D2 queda abierta hasta
  tener la evaluación comparativa (incremento 2).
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

### D2. Modelo base: se decide con datos (abierta)

Candidatos con licencia compatible con uso comercial, a comparar con la batería de evaluación antes de
elegir:

| Candidato | Licencia | Paso a Ollama |
|---|---|---|
| Qwen2.5 1.5B / 7B Instruct | Apache 2.0 | Fusionar adaptador → GGUF (llama.cpp) → `ollama create` |
| Llama 3.2 1B / 3B Instruct | Llama 3.2 Community License (nombre con prefijo «Llama», aviso «Built with Llama», política de uso) | `ADAPTER` directo en el Modelfile |

Descartado como base: `qwen2.5:3b` (Qwen Research License). Detalle y fuentes en
[`docs/training/sources.json`](../training/sources.json) (`base_models`).

### D3. Las fuentes de referencia se usan para entrenar (decisión del propietario)

ATT&CK, CWE, CAPEC, NVD y GitHub Advisory Database se convertirán en ejemplos de entrenamiento.

**Desacuerdo registrado.** La recomendación técnica era llevarlas a la base de conocimiento (RAG) y
reservar el fine-tuning para comportamiento: un modelo de 1,5–7B memoriza mal datos exactos (la
evaluación ya registró una máscara de red inventada) y los datos de vulnerabilidades cambian a diario.
El propietario decide entrenar con ellas; esta ADR fija las condiciones para que el riesgo sea medible:

1. Solo fuentes con `status: approved` en el catálogo; cada ejemplo guarda `source_id`, versión y fecha
   de la fuente.
2. Si los pares pregunta-respuesta se generan con un modelo, la licencia de ese modelo debe permitir
   usar su salida para entrenar, y el modelo queda registrado en el dataset.
3. La evaluación incluye preguntas factuales sobre esas fuentes **no vistas en entrenamiento**, medidas
   antes y después. Un aumento de respuestas factuales incorrectas bloquea la aprobación.
4. **PROPUESTA (no decidida):** limitar el entrenamiento a contenido estable (taxonomías y
   descripciones de CWE/CAPEC/ATT&CK) y no a puntuaciones ni estados de CVE concretos, que caducan.

### D4. La evaluación va antes que el pipeline de entrenamiento

Orden de incrementos revisado: 1 arquitectura y catálogo → **2 evaluación comparativa** → 3 Dataset
Manager → 4 validación, licencias y versionado → 5 pipeline de entrenamiento → 6 registro de modelos →
7 feedback y LinUCB → 8 integración con el router → 9 Training Center → 10 seguridad y release.
Razón: la evaluación decide D2 y es la puerta de publicación; entrenar sin ella no permite saber si un
modelo es mejor.

### D5. Los datos de entrenamiento no van en git

Se guardan en un volumen `nexaro_training`. En el repositorio solo hay metadatos (catálogo de fuentes,
manifiestos de versión con hash). Las 9 áreas del prompt maestro (`01_GENERAL_AI` …
`09_METADATA`) son **etiquetas** del catálogo, no directorios vacíos.

## Trade-offs

- Un servicio más (`trainer`), pero apagado por defecto y sin red: no cambia el despliegue actual.
- Sin GPU local, el entrenamiento serio necesita GPU externa. Eso saca los datos del equipo y solo es
  compatible con Zero Data Retention si el dataset es público o sintético.
- D3 acepta un riesgo de exactitud a cambio de un modelo que responda sin depender de la recuperación.

## Consecuencias

- `requirements/base.txt`, el backend y Ollama no cambian en este incremento.
- Ninguna fuente o modelo entra en un entrenamiento si no está `approved` en el catálogo; un test lo
  impide (`tests/unit/test_training_sources.py`).
