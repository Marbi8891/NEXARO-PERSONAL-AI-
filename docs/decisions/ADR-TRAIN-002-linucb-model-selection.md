# ADR-TRAIN-002: Selección adaptativa de modelos con LinUCB — aplazada

- **Estado:** No adoptada por ahora (2026-12-15). **ADR-0057 sigue vigente:** el router no se ajusta
  automáticamente con el feedback. Esta ADR fija cuándo y cómo reconsiderarlo.
- **Fecha:** 2026-12-15
- **Relacionado:** ADR-0049 (NEXARO Router), ADR-0057 (valoración de respuestas),
  ADR-RUST-PYTHON-001, ADR-TRAIN-001

## Contexto

Los prompts maestros de NEXARO Training piden «conservar LinUCB» y «models_feedback». La auditoría del
2026-12-15 comprobó que **ninguno de los dos existe** en el repositorio. Existe `message_feedback`
(migración 0028: valoración `-1/1` y un motivo de una lista cerrada), con un informe por modelo que
exige `MIN_SAMPLE = 20`.

ADR-0057 descartó ajustar el router automáticamente porque, con pocas valoraciones de pocas personas,
el sistema aprendería del ruido y un cambio silencioso de enrutado no es auditable. Hoy hay un único
usuario: esa razón sigue siendo cierta.

## Decisión

No se implementa LinUCB en este momento. La selección de modelo sigue siendo la del NEXARO Router
(reglas + calidad medida), y la calidad medida vendrá de la evaluación comparativa (ADR-TRAIN-001, D4,
incremento 2), que es reproducible y no depende del volumen de valoraciones.

## Condiciones para reconsiderarlo (DECISION REVIEW)

Se abre una revisión cuando se cumplan **todas**:

1. Al menos 3 usuarios distintos con valoraciones en los últimos 30 días.
2. Al menos 20 valoraciones por par modelo–temática en los pares que se quieran optimizar
   (`MIN_SAMPLE` de ADR-0057).
3. El informe de ADR-0057 muestra diferencias entre modelos que la evaluación reproducible no explica.

## Diseño previsto si se adopta

Para no empezar de cero cuando se cumplan las condiciones:

- LinUCB aportaría el componente `quality` del router. El crate `nexaro-router` ya recibe `quality`
  como dato de entrada, así que calcularlo en Python y pasarlo a ambos motores conserva la paridad.
- Brazos: modelos candidatos. Contexto sin contenido del mensaje (temática, confianza, tramo de
  longitud, presencia de código). Recompensa: valoración del usuario; `too_slow` penaliza latencia.
- Arranque en modo sombra (registra qué habría elegido sin cambiar el enrutado), activación por un
  administrador, cada decisión auditada, apagado = comportamiento actual exacto.
- El feedback nunca modifica pesos de modelos ni entra en datasets por esta vía.

## Consecuencias

- Sin tabla nueva ni configuración nueva.
- El incremento 7 de ADR-TRAIN-001 se limita a feedback con corrección y cola de curación hacia
  datasets; no incluye LinUCB.
