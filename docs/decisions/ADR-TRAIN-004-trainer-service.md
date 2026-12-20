# ADR-TRAIN-004: Servicio `trainer` y pipeline de entrenamiento LoRA

- **Estado:** Propuesta (incremento 5), pendiente de revisión del propietario.
- **Fecha:** 2026-12-20
- **Relacionado:** ADR-TRAIN-001 (D1, D2, D5), ADR-TRAIN-003, [`docs/training/ARCHITECTURE.md`](../training/ARCHITECTURE.md)

## Contexto

ADR-TRAIN-001 D1 fija que nunca se entrena dentro del backend: la API encola y un servicio
`trainer` aparte (perfil de Compose `training`, sin red y sin socket de Docker) ejecuta. Faltaba
decidir cómo se comunican, de dónde salen los pesos del modelo base sin red y qué se entrena
exactamente en un equipo sin GPU (i7-8565U, 31,8 GB).

## Decisiones

### D1. Contrato por ficheros: el trainer no ve la base de datos

El backend registra el trabajo en `training_jobs` (migración 0039) y publica `jobs/<id>/job.json`
en el volumen de entrenamiento. El trainer toma el trabajo creando `claim` con `O_EXCL`, escribe
`status.json` (con el progreso mientras entrena) y deja el adaptador en `jobs/<id>/adapter/`. El
backend vuelca `status.json` en la base al listar los trabajos (`sync_jobs`).

El trainer monta **solo** la subcarpeta `training` del volumen de datos (`volume.subpath`, Docker
Compose ≥ 2.27). No ve `nexaro.db`, las conversaciones ni los documentos de nadie.

Razón: el proceso con más código de terceros (torch, transformers, peft) es el que menos datos debe
ver. Una cola en la base habría exigido montar `nexaro.db` en ese contenedor.

### D2. Ejecución a demanda, no un servicio permanente

`docker compose --profile training run --rm trainer` ejecuta los trabajos pendientes y termina. No
hay proceso esperando ni consumiendo memoria entre entrenamientos.

### D3. Pesos fuera del trainer: `trainer-fetch` y un volumen propio

`trainer-fetch` es el único servicio del perfil con red. Descarga solo modelos `base_model`
aprobados en el catálogo, solo los ficheros necesarios, y fija la revisión exacta (commit de Hugging
Face) en `nexaro-fetch.json`. Los pesos van al volumen `nexaro_models`, que el trainer monta en solo
lectura y que **no** entra en las copias de seguridad: se pueden volver a descargar. Los
adaptadores, sí, porque viven en `/data/training`.

### D4. Qué se entrena en CPU

- LoRA sobre las proyecciones de atención (`q/k/v/o_proj`), float32, lote 1 con acumulación de
  gradiente y sin checkpoints intermedios.
- La pérdida se calcula solo sobre la **última respuesta del assistant**; el resto es contexto.
- `TRAINER_MAX_PARAMS_B` (2 por defecto) rechaza el modelo antes de cargarlo: en este equipo se
  valida el pipeline con Qwen2.5 1.5B. El 7B necesita GPU.
- El trainer comprueba el SHA-256 del dataset antes de entrenar: si el fichero cambió, no entrena.

### D5. Fuera de este incremento

Fusionar el adaptador, convertir a GGUF y publicarlo en Ollama llega con el registro de modelos
(incremento 6). Evaluar el adaptador con `quality_eval.py` como puerta de publicación, también.

## Trade-offs

- `volume.subpath` exige Docker Compose ≥ 2.27 y que la carpeta `training` exista: el backend la
  crea en la primera importación de un dataset.
- La CI no instala torch (unos 3 GB con CUDA desde PyPI). El entrenamiento real se prueba en
  `tests/integration/test_trainer_lora.py`, que se omite sin torch, con un Qwen2 diminuto.
- La imagen del trainer instala torch desde el índice de PyTorch para CPU, que la CI no audita con
  `pip-audit`.

## Consecuencias

- Nuevos: `Dockerfile.trainer`, `requirements/trainer.txt`, servicios `trainer` y `trainer-fetch`,
  volumen `nexaro_models`, migración 0039, `nexaro_training.jobs` y `nexaro_training.protocol`.
- CLI: `train` (encolar) y `jobs` (sincronizar y listar).
- `requirements/base.txt` y la imagen del backend no cambian.
