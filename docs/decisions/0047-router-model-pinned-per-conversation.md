# ADR-0047: El router fija el modelo durante toda la conversación

- **Estado:** Sustituida por [ADR-0049](0049-router-topic-per-turn-with-switch-cost.md) (2026-12-06)
- **Fecha:** 2026-12-06
- **Revisa:** ADR-0032 («cada turno vuelve a elegir»)

## Contexto

Con «Según la tarea» (`model: "router"`), ADR-0032 hacía que cada turno eligiera modelo de nuevo. Las medidas del 6 de diciembre en el equipo de despliegue (i7-8565U, `qwen2.5:3b` y `qwen2.5-coder:3b` en CPU) muestran el coste:

- Ollama reutiliza el prompt ya evaluado si empieza igual, pero **cada modelo tiene su propia caché**.
- En las conversaciones reales, el router alternaba `qwen2.5` y `qwen2.5-coder` entre turnos. Cada cambio obligaba a releer el prompt completo, hasta unos 2 700 tokens a unos 23 tokens/s, es decir, **40–160 s hasta la primera palabra** frente a 0,4–2 s con la caché.

## Opciones

| | Opción | Ventajas | Inconvenientes |
|---|---|---|---|
| A | Mantener ADR-0032: elegir en cada turno | El modelo más adecuado para cada mensaje | Releer todo el historial en cada cambio de modelo |
| B | Fijar el modelo del primer turno, **en memoria** | Sin migración; elimina los cambios de modelo dentro de la conversación | Tras reiniciar el backend, el siguiente turno vuelve a elegir una vez |
| C | Fijar el modelo del primer turno, **en la base** (columna nueva) | Sobrevive a reinicios | Migración de esquema (SQLite y PostgreSQL) para un beneficio marginal frente a B |

## Decisión

**B**, aprobada por el propietario el 2026-12-06 tras el diagnóstico de rendimiento.

- La conversación guarda `router` como hasta ahora. El servicio recuerda, en memoria, el modelo que eligió el router en el primer turno con modelo preferido.
- Los turnos siguientes usan ese modelo **mientras siga instalado**. Si se desinstala, el router vuelve a elegir y fija el nuevo.
- La tarea se sigue clasificando en cada turno: se muestra al usuario y la usan las preferencias por tarea al fijar el modelo.
- La respuesta añade `routing.pinned: true` solo cuando se reutiliza el modelo fijado. Es un campo aditivo y la interfaz lo indica.
- Un modelo elegido explícitamente por el usuario tiene prioridad, como antes (precedencia de ADR-0032).
- Memoria acotada a 2 048 conversaciones (LRU): las menos recientes se olvidan y su siguiente turno vuelve a elegir.

## Trade-offs y consecuencias

- Un mensaje de código dentro de una conversación general no se enviará a `qwen2.5-coder`. Para eso, el usuario puede elegir el modelo explícitamente o abrir otra conversación.
- **ASSUMPTION:** el backend corre en un solo proceso (`uvicorn` sin `--workers`, como en `compose.yaml` y el `Dockerfile`). Con varios procesos, cada uno tendría su propia memoria y el efecto se diluiría. En ese caso, pasar a la opción C.
- El modo sombra de Rust (PR #116) compara la decisión del router **antes** de aplicar el modelo fijado, que no forma parte del contrato de paridad.

## Revisión B1 (2026-12-06): no fijar un especialista de código para todo

**Evidencia.** Prueba real en el equipo de despliegue, ya con este ADR aplicado: una conversación que empezó con una pregunta de código quedó fijada a `qwen2.5-coder:3b`, y ese modelo respondió también las preguntas generales. Dos respuestas generales salieron degradadas, con repeticiones y una enumeración en bucle de diez líneas casi idénticas.

**Decisión** (aprobada por el propietario):

- Si el modelo fijado es de una familia que el router solo usa para código (`qwen2.5-coder`, `deepseek-coder`, `codellama`: las de `DEFAULT_PREFERENCES["coding"]` que no aparecen en ninguna otra tarea) y llega un mensaje que no es de código, la conversación pasa **una sola vez** al modelo que el router elige para ese mensaje y fija ese.
- Las preguntas de código posteriores siguen con el modelo general: no se vuelve al especialista, porque cada cambio relee todo el historial.
- Si no hay ningún modelo general instalado, se conserva el especialista.
- Coste: como mucho un fallo de caché adicional por conversación.
- Un override de código (`NEXARO_ROUTER_MODEL_CODING`) que no pertenezca a esas familias no se trata como especialista.
