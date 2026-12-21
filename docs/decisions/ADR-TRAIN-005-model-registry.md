# ADR-TRAIN-005: Registro de modelos afinados, publicación en Ollama y puerta de evaluación

- **Estado:** Propuesta (incremento 6), pendiente de revisión del propietario. D1 decidida por el
  propietario el 2026-12-21.
- **Fecha:** 2026-12-21
- **Relacionado:** ADR-TRAIN-001, ADR-TRAIN-004, registro de modelos de APEX
  (`apps/api/nexaro_api/model_registry.py`), [`docs/training/ARCHITECTURE.md`](../training/ARCHITECTURE.md)

## Contexto

El incremento 5 deja un adaptador LoRA en safetensors. Para que NEXARO lo use falta publicarlo en
Ollama, comprobar que mejora sin estropear nada, y poder activarlo y volver atrás.

NEXARO ya tiene un registro de modelos (APEX A3), pero no guarda nada: describe en cada consulta lo
que hay instalado en Ollama y su uso. Un modelo afinado necesita estado persistente: de qué trabajo
viene, si pasó la evaluación, quién lo aprobó y cuál está en uso.

## Decisiones

### D1. Publicar el adaptador en GGUF sobre el base de Ollama (decisión del propietario)

El trainer convierte el adaptador con `convert_lora_to_gguf.py` de llama.cpp (release b13560,
fijada por commit en `Dockerfile.trainer`). El backend lo sube a Ollama (`/api/blobs`) y crea el
modelo con `FROM <base> + ADAPTER` (`/api/create`). El base es el que ya está instalado en Ollama,
cuya etiqueta guarda el catálogo (campo `ollama` de cada modelo base).

Alternativa descartada: fusionar el adaptador y cuantizar a Q4_K_M. Son ~1 GB por versión, una
conversión lenta en CPU y un binario más (`llama-quantize`).

Coste aceptado: el adaptador se entrenó sobre los pesos en float32 y se aplica sobre el base
cuantizado. La desviación existe y la mide la evaluación (D3), que se hace sobre el modelo
publicado, no sobre el de entrenamiento.

Si la conversión falla, el trabajo no se pierde: el adaptador en safetensors se conserva y la
conversión se repite con `trainer export <id>`.

### D2. Registro propio para los afinados; el de APEX no cambia

La tabla `training_models` (migración 0040) guarda un adaptador por trabajo con su ciclo de vida:
`registered → published → approved → active`, más `rejected` y `retired`. El historial es la
auditoría (`target_type = 'training_model'`), sin tabla nueva. Una vez publicados, el registro de
APEX los ve como cualquier otro modelo instalado, con su uso medido.

- **Publicado no significa en uso:** solo hace falta para poder evaluarlo.
- **Un solo activo por dataset:** lo garantiza un índice único parcial. Activar uno devuelve el
  anterior a `approved`.
- **Rollback:** retira el activo (lo borra de Ollama; el adaptador se conserva) y reactiva el último
  que estuvo activo antes. Si no hay ninguno, se vuelve al modelo base.

### D3. Puerta de aprobación: dos condiciones y una persona

1. **Mejora en su tarea:** la pérdida en test del adaptador es menor que la del base. El trainer la
   mide en el split de test (ADR-TRAIN-003), con y sin el adaptador sobre el mismo modelo.
2. **Sin regresión general:** en `quality_eval.py`, el candidato aprueba al menos tantos casos como
   el base (menos una tolerancia, 0 por defecto) sobre los mismos casos y en la misma ejecución,
   ya publicados en Ollama.

Después, un administrador aprueba. El registro lee la salida de `--save-answers` y no cambia
`quality_eval.py`.

## Trade-offs

- La evaluación se lanza aparte (`quality_eval.py` necesita Ollama y, con `--run-code`, Docker en
  el anfitrión) y se registra después. No se automatiza aún para no ejecutar Docker desde el
  backend.
- Rollback y retirada borran el modelo de Ollama. Para reactivarlo habría que volver a publicarlo.
- llama.cpp fija transformers 4.57.6 para su conversor, pero se ha verificado (2026-12-21) que la
  release b13560 convierte con transformers 5.27, el entorno del trainer. El resultado es un GGUF
  con `general.type = adapter`, `adapter.type = lora` y arquitectura `qwen2`
  (`test_real_gguf_export_is_a_lora_adapter_for_ollama`, que se ejecuta con `LLAMA_CPP_DIR`). Si
  una versión futura rompe la compatibilidad, el plan B es un entorno aparte con la versión que
  fije llama.cpp, solo para convertir.

## Consecuencias

- Migración 0040, `nexaro_training.registry`, `nexaro_training.ollama` (cliente síncrono:
  blobs, show, create y delete) y `nexaro_trainer.export`.
- Catálogo: campo opcional `ollama` en los modelos base.
- CLI: `model list|history|register|publish|evaluate|approve|reject|activate|rollback|retire`.
- El router usa el modelo activo a partir del incremento 8.
