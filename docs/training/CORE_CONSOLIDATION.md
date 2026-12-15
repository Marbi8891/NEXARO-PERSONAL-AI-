# Consolidación del núcleo NEXARO AI

Fecha: 2026-12-15

## Objetivo

Mantener el núcleo de inferencia estable mientras se incorporan entrenamiento, evaluación y aprendizaje controlado. Ningún incremento de entrenamiento debe cambiar por accidente el router, el proveedor de inferencia ni los modelos instalados.

## Límites entre componentes

| Componente | Responsabilidad | No debe hacer |
|---|---|---|
| AI Gateway | Adaptar proveedores, invocar modelos y aplicar límites de petición | Entrenar modelos o modificar pesos |
| Router Python | Clasificar tareas y elegir candidatos con reglas y métricas | Aprender online sin evaluación y control de regresión |
| Router Rust | Ejecutar la misma lógica en modo sombra/pruebas | Mantener reglas distintas de Python |
| Model Registry APEX | Mostrar modelos instalados, configurados y medidos | Confundir instalación con aprobación de licencia |
| Training Catalog | Registrar procedencia, licencia y estado de fuentes/modelos | Descargar modelos o datasets automáticamente |
| Dataset Manager | Normalizar, validar, dividir y versionar datos | Admitir fuentes no aprobadas o filtrar datos en cuarentena |
| Training Engine | Ejecutar trabajos aislados sobre versiones aprobadas | Acceder al backend, al socket Docker o a Ollama |
| Evaluation Engine | Medir modelos y adaptadores con conjuntos versionados | Publicar automáticamente un modelo |

## Contratos que no se deben romper

1. **Inferencia separada del entrenamiento.** El backend y el AI Gateway no incorporan dependencias de PyTorch, Transformers, PEFT o TRL.
2. **Router estable.** No se cambian router_rules.json, los pesos ni el contrato Python/Rust dentro de un incremento de entrenamiento. Cualquier cambio futuro exige fixtures diferenciales y pruebas de regresión.
3. **Modelos originales inmutables.** Un adaptador se almacena como artefacto versionado separado. Nunca sobrescribe ni elimina un modelo Ollama existente.
4. **Procedencia verificable.** Cada ejecución referencia el ID y SHA-256 de una versión de dataset, el ID y licencia del modelo base, la configuración, el código y los artefactos resultantes.
5. **Aprobación explícita.** Solo versiones de dataset en estado approved y modelos base aprobados para uso comercial pueden entrar en entrenamiento. Cualquier cuarentena bloquea la ejecución.
6. **Evaluación antes de publicación.** Un adaptador queda en estado candidato hasta superar los umbrales de calidad, seguridad y regresión definidos para su tarea.
7. **Aislamiento.** El proceso de entrenamiento no recibe red, credenciales, socket Docker, secretos ni acceso al volumen de datos principal. Solo recibe los ficheros aprobados y un directorio de salida limitado.
8. **Hardware conservador.** El primer perfil CPU se limita a Qwen2.5 1.5B. Modelos mayores requieren una decisión explícita de infraestructura; no se intenta forzar su entrenamiento en el portátil.

## Secuencia de desarrollo

1. Consolidar estos límites y terminar el ciclo de estados de datasets.
2. Implementar un planificador que rechace modelos o datasets no aprobados.
3. Añadir el ejecutor LoRA CPU como servicio aislado y opcional.
4. Registrar ejecuciones, checkpoints y métricas sin modificar los modelos originales.
5. Integrar feedback y evaluación offline.
6. Considerar selección adaptativa solo cuando existan muestras suficientes y un experimento medible.

## Estado de implementación

- Incremento 4: CI completa con éxito en el commit 557f502fc5bdd2460f79810c0d7ad06b7d924f37.
- Núcleo: límites entre inferencia, router, registro, datasets, entrenamiento y evaluación documentados.
- Ciclo de datasets: función de transición auditada y CLI para aprobar, rechazar y archivar versiones.
- Planificador: valida estado, licencia, manifiesto, SHA-256, splits y perfil CPU permitido; solo genera un plan, no ejecuta entrenamiento.
- Perfil inicial: qwen2.5-1.5b-instruct, Apache-2.0, LoRA CPU.
- Pendiente: servicio ejecutor aislado, persistencia de jobs/checkpoints, evaluación de adaptadores y publicación controlada.
- LinUCB permanece aplazado; el feedback actual de un único usuario no justifica aprendizaje online.
