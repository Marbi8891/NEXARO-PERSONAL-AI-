# ADR-0033: Instalar y desinstalar modelos desde Administración

- **Estado:** Aceptada
- **Fecha:** 2026-11-29

## Contexto

Hasta ahora los modelos solo se instalaban por terminal (`scripts/ollama_model.py ensure`, `make
model`). En el ThinkPad (Windows, PowerShell) eso es incómodo para probar modelos, y NEXARO Router
(ADR-0032) gana valor con varios modelos instalados.

## Decisión

- Administración → Modelos: formulario «Instalar un modelo» (nombre exacto de la biblioteca de
  Ollama) y «Desinstalar» en cada modelo instalado. **Solo administradores** de plataforma.
- `POST /api/admin/models/pull` con SSE (`start`, `progress`, `done`, `error`): reenvía el progreso
  real de `/api/pull` de Ollama. `DELETE /api/admin/models?name=` usa `/api/delete`.
- El gateway expone `pull_model`/`delete_model` del proveedor principal; otros proveedores
  (Bedrock, SageMaker) no los tienen y la API responde 422.
- **Límites:**
  - Una descarga a la vez por proceso (cerrojo): ocupa red, disco y a Ollama.
  - No se pueden desinstalar los modelos de las rutas configuradas (409): dejarían el chat sin
    modelo.
  - Nombre validado con el mismo patrón que el selector del chat.
  - Espera máxima de 5 min **entre** líneas de progreso, sin límite total (una descarga de varios
    GB puede tardar mucho).
  - Errores de Ollama: «modelo inexistente» se explica al usuario; el resto se muestra genérico
    (sin URLs internas).
- Confirmación antes de instalar («ocupa varios GB») y de desinstalar. Ollama no da el tamaño
  antes de empezar: se ve en el progreso.
- Auditoría: `admin.model_pull` (éxito o fallo) y `admin.model_delete`, con el nombre del modelo.

## Alternativas descartadas

- **Mostrar el tamaño antes de descargar:** exigiría consultar el registro de Ollama desde el
  backend (red externa, otra API). No compensa hoy.
- **Descargas en segundo plano con cola persistente:** más complejidad sin necesidad demostrada;
  la descarga vive mientras la petición esté abierta.

## Consecuencias

- Cancelar la descarga cierra la conexión con Ollama. **VERIFY:** que Ollama detenga la descarga
  al cerrarse la conexión y reanude lo ya bajado en el siguiente intento (comportamiento observado
  de `ollama pull`, no comprobado aquí contra Ollama real).
- Si se cambia de pestaña durante una descarga, la descarga sigue; al volver, el formulario indica
  que hay una en curso y se refresca al terminar.
- Un modelo nuevo no lo usa NEXARO Router salvo que esté en sus preferencias o en
  `NEXARO_ROUTER_MODEL_*`.
