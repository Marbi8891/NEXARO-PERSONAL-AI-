# NEXARO Training — arquitectura

Decisiones en [ADR-TRAIN-001](../decisions/ADR-TRAIN-001-training-engine.md) y
[ADR-TRAIN-002](../decisions/ADR-TRAIN-002-linucb-model-selection.md). Auditoría en [AUDIT.md](AUDIT.md).

## Vista general

```
                 ┌────────────────────────── backend (sin dependencias de ML) ──────────────────────────┐
 Administrador ─▶│ /api/admin/training/...  →  packages/nexaro_training/                                   │
 (sesión, MFA)   │   sources   catálogo y licencias (nexaro_training/sources.json → tabla)                  │
                 │   datasets  importar → normalizar (messages) → validar → hash → duplicados → PII →      │
                 │             cuarentena → split determinista train/val/test                               │
                 │   registry  versiones Draft→Training→Evaluation→Approved/Rejected→Production→Archived    │
                 │   evaluation  quality_eval.py → informe → puerta «no peor que la base» → quality del router│
                 └───────────────┬───────────────────────────────────────────────────────▲──────────────┘
                                 │ trabajo `queued` en la BD                             │ métricas, estado
                                 ▼                                                       │
                 ┌──────────── trainer (perfil Compose `training`, apagado) ─────────────┴──────────────┐
                 │ torch CPU + transformers + peft + trl · sin red · sin socket Docker · límites RAM/CPU │
                 │ volumen nexaro_training (datos, checkpoints, adaptadores)                           │
                 └──────────────────────────────┬──────────────────────────────────────────────────────┘
                                                ▼ tras aprobación humana
                 Qwen2.5 1.5B/7B: fusionar adaptador → GGUF (llama.cpp) → ollama create
                                                ▼
                 Ollama (`ollama-local`) → evaluación de nuevo → catálogo del router (paridad Rust)
```

## Reglas

- **Nunca se entrena dentro de un endpoint.** La API solo encola.
- Datos de entrenamiento fuera de git (volumen `nexaro_training`); en el repo, solo metadatos.
- Nada entra en un dataset sin `status: approved` en el catálogo; nada de usuarios sin curación humana.
- Las fuentes de referencia (ATT&CK, CWE, CAPEC, NVD, GHSA) van a NEXARO Knowledge (RAG), no a los pesos.
- Solo un administrador con sesión aprueba y publica; claves de API y agentes, no.
- Rollback: reactivar la versión anterior en `Production` (el modelo anterior sigue en Ollama).

## Incrementos (orden revisado, ADR-TRAIN-001 D4)

| # | Incremento | Entregable | Dependencias nuevas |
|---|---|---|---|
| 1 | Arquitectura y catálogo | Esta carpeta, ADR-TRAIN-001/002, `sources.json` + test | Ninguna |
| 2 | **Evaluación comparativa** | `scripts/eval_to_router_quality.py` (caso→temática, calidad por modelo y temática), procedimiento en `AI_EVALUATION.md`, línea base de los modelos instalados y de Qwen2.5 1.5B/7B | Ninguna |
| 3 | Dataset Manager ✅ | `packages/nexaro_training/` (catálogo → tabla, datasets, versiones inmutables, CLI), migración 0037 | Ninguna |
| 4 | Validación, licencias y versionado ✅ | Datos personales, secretos y prompt injection → cuarentena; split por hash; aprobación (ADR-TRAIN-003, migración 0038) | Ninguna |
| 5 | Pipeline de entrenamiento ✅ | Servicios `trainer` y `trainer-fetch`, LoRA en CPU, cola por ficheros (ADR-TRAIN-004, migración 0039) | `torch` (CPU), `transformers`, `peft`, `accelerate` (solo en la imagen `trainer`; `trl` y `datasets` no hacen falta) |
| 6 | Registro de modelos ✅ | Adaptador GGUF publicado en Ollama, estados, historial (auditoría), rollback y puerta de evaluación (ADR-TRAIN-005, migración 0040) | Conversor de llama.cpp (solo en la imagen `trainer`) |
| 7 | Feedback | Corrección en la valoración y cola de curación hacia datasets (LinUCB aplazado, ADR-TRAIN-002) | Ninguna |
| 8 | Integración con el router | Modelos aprobados en el catálogo, paridad Rust | Ninguna |
| 9 | Training Center | Vista en Administración (ES Modules, diseño actual) | Ninguna |
| 10 | Seguridad, pruebas y release | Pruebas de regresión y de seguridad, documentación | Ninguna |

## Dataset Manager (incremento 3)

- **Catálogo:** `packages/nexaro_training/sources.json` (va en la imagen; antes en `docs/training/`)
  se refleja en `training_sources` en cada alta o importación. Una entrada que desaparece del JSON
  pasa a `quarantine`; no se borra porque la referencian versiones antiguas.
- **Puerta de fuente:** solo importa una fuente `approved`, de uso `training` o `eval`, con uso
  comercial `yes`/`yes_with_conditions` y que cubra el área del dataset.
- **Versión:** JSONL de entrada (`messages`, `instruction/input/output` o `prompt/completion|response`)
  → normalizado a `{"messages": [...]}` (system opcional al inicio, user/assistant alternados,
  termina en assistant) → sin duplicados exactos → `datasets/<id>/vNNNN-<sha12>.jsonl` +
  `.manifest.json` en `TRAINING_DATA_PATH` (vacío = `<carpeta de la BD>/training`). La versión nace
  `draft`, guarda la licencia de la fuente en ese momento y no se puede importar dos veces el mismo
  contenido (UNIQUE por SHA-256). Las líneas rechazadas se cuentan y se informan las 20 primeras.
- **Transacciones:** el fichero se procesa sin bloqueo de escritura de SQLite; solo el alta final
  (número de versión, comprobación de duplicado e INSERT) va en `BEGIN IMMEDIATE`.
- **Uso** (dentro del contenedor; las operaciones que escriben exigen un administrador activo y
  quedan en la auditoría):

  ```bash
  docker compose exec backend python -m nexaro_training create --admin TU_CORREO \
      --name python-tutor --area 02_SOFTWARE_ENGINEERING
  docker compose cp datos.jsonl backend:/data/entrada.jsonl
  docker compose exec backend python -m nexaro_training import --admin TU_CORREO \
      --dataset python-tutor --source python-docs --file /data/entrada.jsonl
  docker compose exec backend python -m nexaro_training versions --dataset python-tutor
  ```

- **Validación (incremento 4, [ADR-TRAIN-003](../decisions/ADR-TRAIN-003-dataset-validation.md)):**
  cada registro pasa por detectores deterministas (correo, teléfono, DNI/NIE, IBAN, tarjeta,
  secretos y prompt injection). Lo marcado va a `vNNNN-<sha12>.quarantine.jsonl` y no entra en el
  entrenamiento; el manifiesto, la base y la auditoría solo guardan recuentos por tipo. El conjunto
  train/val/test (80/10/10) lo decide el hash de cada línea; `iter_split()` lo lee en streaming.
  Un administrador aprueba o rechaza cada versión `draft`:

  ```bash
  docker compose exec backend python -m nexaro_training approve --admin TU_CORREO \
      --dataset python-tutor --version 1
  ```

- **Pendiente:** API y vista de Administración (incremento 9).
- **Copias de seguridad:** `/data/training` entra en todas las copias como `training.tar.gz`
  (decisión del 2026-12-20; ver `BACKUP_RESTORE.md`). Con `TRAINING_DATA_PATH` fuera de `/data`,
  no entra.

## Entrenamiento (incremento 5, [ADR-TRAIN-004](../decisions/ADR-TRAIN-004-trainer-service.md))

```bash
# 1. Una vez: descargar el modelo base (el único paso con red)
docker compose --profile training build trainer
docker compose --profile training run --rm trainer-fetch --base-model qwen2.5-1.5b-instruct

# 2. Encolar sobre una versión APROBADA (max_steps corto para validar el pipeline)
docker compose exec backend python -m nexaro_training train --admin TU_CORREO \
    --dataset python-tutor --version 1 --base-model qwen2.5-1.5b-instruct --param max_steps=50

# 3. Entrenar (sin red; termina al acabar) y ver el resultado
docker compose --profile training run --rm trainer
docker compose exec backend python -m nexaro_training jobs
```

El adaptador queda en `/data/training/jobs/<id>/adapter/` (entra en las copias de seguridad). Los
pesos base, en el volumen `nexaro_models` (no entran: se vuelven a descargar).

## Registro y publicación (incremento 6, [ADR-TRAIN-005](../decisions/ADR-TRAIN-005-model-registry.md))

El trainer ya deja `adapter.gguf` junto al adaptador. Desde ahí:

```bash
CLI="docker compose exec backend python -m nexaro_training"
$CLI model register --admin TU_CORREO --job <id_trabajo>
$CLI model publish  --admin TU_CORREO --model nexaro-ft/python-tutor:v1-xxxxxxxx

# Evaluar base y candidato en la misma ejecución (ver la cabecera de quality_eval.py)
python scripts/quality_eval.py --base-url http://ollama:11434 \
    --models qwen2.5:1.5b-instruct,nexaro-ft/python-tutor:v1-xxxxxxxx --save-answers eval.json
docker compose cp eval.json backend:/data/eval.json
$CLI model evaluate --admin TU_CORREO --model nexaro-ft/python-tutor:v1-xxxxxxxx --answers /data/eval.json

$CLI model approve  --admin TU_CORREO --model nexaro-ft/python-tutor:v1-xxxxxxxx
$CLI model activate --admin TU_CORREO --model nexaro-ft/python-tutor:v1-xxxxxxxx
$CLI model rollback --admin TU_CORREO --dataset python-tutor   # vuelve al anterior o al base
```

Si la conversión a GGUF falló, se repite sin reentrenar:
`docker compose --profile training run --rm trainer export <id_trabajo>`.

## Perfiles de especialización

Los perfiles del prompt maestro son configuración sobre las 8 temáticas del router, no un modelo por
perfil:

| Perfil | Temática del router |
|---|---|
| GENERAL AI | `general` |
| SOFTWARE ENGINEERING | `coding` |
| CYBERSECURITY | `cybersecurity` |
| DATA ANALYSIS | `data` |
| TECHNICAL RESEARCH | `research` |
| AI AGENTS | Agentes de EAP (no es temática del router) |
| SYSTEM ADMINISTRATION | `coding` (decisión del 2026-12-15; una temática propia solo si la evaluación lo justifica, porque cambia `router_rules.json` y la paridad Rust) |

Un perfil solo recibe un adaptador propio cuando la evaluación demuestra que elegir otro modelo o
cambiar el prompt no basta.
