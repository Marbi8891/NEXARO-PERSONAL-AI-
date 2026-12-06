# Plan de reconciliación de la PR #79 con main

## Estado de partida

Comparación realizada contra `main` en `66d31afffcc6116323f714e34bfbd1f7a5d7264c` y el head de la PR #79, `a50a8cec4db8f66ba6fdcf07e848b040963d1c02`.

- 62 commits exclusivos en la rama de la PR.
- 90 commits exclusivos en main.
- Estado: divergido.
- Base común: `2a05b5e0b1289a105660b5c0f90846ad8c71c5a6`.
- 13 archivos afectados por la comparación.

No hacer merge, rebase forzado ni reset de la rama original. La PR #79 se conserva como referencia hasta completar la reconciliación.

## Inventario por archivo

| Archivo | Cambio de #79 | Tratamiento propuesto |
|---|---|---|
| `packages/ai_gateway/router.py` | Clasificación, complejidad, preferencias, metadatos y candidatos | **Prioridad 1.** Fijar como fuente semántica Python. Comparar contra main función por función. Portar solo comportamiento que siga siendo válido y añadir pruebas de regresión. |
| `packages/ai_gateway/schemas.py` | Campos de candidatos y metadatos de routing | Revisar compatibilidad con los esquemas actuales de main. Mantener campos opcionales y defaults compatibles; comprobar serialización y validación. |
| `packages/ai_gateway/gateway.py` | Fallback ordenado, inventario de capacidades, caché y telemetría | **Prioridad 2.** Separar cambios independientes: fallback de candidatos, caché y logs. Verificar límites de proveedor, cancelación, streaming y concurrencia. No copiar el archivo completo. |
| `products/personal_ai/service.py` | Integración del router y temperatura por tarea | Reconciliar después de router/gateway. Confirmar que chat y streaming comparten la ruta correcta, que el override manual prevalece y que el fallback no altera la selección manual. |
| `apps/api/nexaro_api/assist.py` | Uso del router en experiencias y temperatura automática | Revisar las interfaces actuales de `AppContext` y `CompletionRequest`. Portar solo si el flujo sigue vigente; probar tareas explícitas, temperatura manual y fallback. |
| `apps/api/nexaro_api/model_registry.py` | Reutilización del inventario y capacidades | Comparar con el registro actual de main. Evitar llamadas duplicadas al proveedor y verificar el significado de datos desconocidos. |
| `scripts/model_evaluation.py` | Orquestador de calidad y benchmarks | Tratar como herramienta independiente. Revisar CLI, timeouts, ejecución de código en sandbox, medición de recursos y salidas antes de incorporarla. |
| `AI_EVALUATION.md` | Documentación de evaluación | Integrar después de validar el script y actualizar comandos/rutas según main. |
| `tests/unit/test_ai_router.py` | Pruebas de selección y clasificación | No copiar a ciegas. Extraer casos de regresión y adaptarlos a las APIs actuales. |
| `tests/unit/test_gateway.py` | Fallback, telemetría y caché | Portar pruebas por comportamiento, manteniendo fixtures y contratos actuales. |
| `tests/unit/test_model_evaluation.py` | Pruebas del script de evaluación | Integrar junto al script tras revisar dependencias y aislamiento. |
| `tests/integration/test_router_temperature.py` | Precedencia de temperatura | Conservar como prueba de contrato y ampliar para override manual. |
| `tests/frontend/e2e.mjs` | Ajustes menores de E2E | Revisar el diff con main; aplicar únicamente si corrige un comportamiento reproducible y no elimina cobertura. |

## Orden seguro de trabajo

1. Crear una rama nueva desde main para cada bloque de reconciliación. No modificar la rama original de #79.
2. Fijar una referencia Python revisada: clasificación, complejidad, preferencias, capacidades, contexto, desempates, overrides, candidatos y fallback.
3. Reconciliar primero router y esquemas; ejecutar pruebas unitarias específicas y el conjunto de calidad.
4. Reconciliar gateway en cambios pequeños: selección de candidatos, comprobación de modelos instalados, fallback, streaming, caché y telemetría. Cada cambio debe tener pruebas propias.
5. Integrar Personal AI y experiencias después de estabilizar las interfaces del gateway.
6. Incorporar el registro de modelos y el script de evaluación como bloques separados.
7. Ejecutar CI completo y revisar el diff final contra main. Abrir PRs pequeñas con trazabilidad a #79; no convertir la PR divergida en una fusión masiva.
8. Mantener la PR #79 abierta hasta decidir, con el diff reconciliado y pruebas verdes, si se cierra como sustituida o se actualiza mediante un mecanismo seguro.

## Puertas de aceptación

- No se pierde ninguna funcionalidad vigente de main.
- Pruebas de regresión para clasificación, complejidad, candidatos, capacidades conocidas/desconocidas, contexto, overrides y fallback.
- Temperatura manual prevalece siempre sobre la automática.
- La selección manual no cae silenciosamente a otro modelo.
- Streaming solo puede cambiar de candidato antes de emitir el primer fragmento.
- La telemetría no contiene prompts ni datos personales.
- Inventario y caché no convierten datos desconocidos en capacidades negativas o positivas.
- CI completo, seguridad y revisión de cambios pasan en cada PR.
- El router Python reconciliado queda fijado como referencia antes de exigir paridad diferencial a Rust.

## Relación con Python/Rust

La reconciliación de #79 fija la referencia funcional Python. No autoriza a Rust a decidir modelos. La paridad Rust debe comparar todos los campos de salida contra esa referencia con fixtures compartidas y pruebas diferenciales reales. Después se medirán p50/p95, throughput, memoria y coste de serialización. Si no hay mejora reproducible, Python seguirá siendo el motor operativo.

## Estado

Plan documental. No modifica runtime, configuración, infraestructura ni la rama de la PR #79.
