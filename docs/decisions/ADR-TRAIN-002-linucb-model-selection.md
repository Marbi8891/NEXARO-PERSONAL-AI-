# ADR-TRAIN-002: Selección adaptativa de modelos con LinUCB (revisión de ADR-0057, opción 1)

- **Estado:** Aceptada por el propietario el 2026-12-15 (DECISION REVIEW de ADR-0057). Implementación
  en el incremento 7 (ver ADR-TRAIN-001, D4). Punto NEEDS_HUMAN: el modo de arranque (D3).
- **Fecha:** 2026-12-15
- **Relacionado:** ADR-0049 (NEXARO Router), ADR-0057 (valoración de respuestas),
  ADR-RUST-PYTHON-001, ADR-TRAIN-001

## Contexto

ADR-0057 descartó «ajustar automáticamente los pesos del router» porque, con pocas valoraciones de
pocas personas, el sistema aprendería del ruido y un cambio silencioso de enrutado no es auditable.

La auditoría del 2026-12-15 comprobó que **LinUCB no existe** en el repositorio y que no hay tabla
`models_feedback`: existe `message_feedback` (migración 0028: valoración `-1/1` y un motivo de una lista
cerrada), con un informe por modelo que exige `MIN_SAMPLE = 20`.

El 2026-12-15 el propietario decide crear LinUCB ya.

**Desacuerdo registrado.** La recomendación técnica era mantener ADR-0057 hasta tener volumen y más de
un usuario. Las medidas de D3–D5 existen para que la objeción original (ruido y falta de auditoría)
quede cubierta sin bloquear la decisión.

## Qué es y qué no es

- LinUCB es un *bandit contextual*: elige entre modelos instalados (brazos) según el contexto de la
  petición y aprende de la recompensa observada. **Optimiza la selección de modelo, no entrena pesos.**
- No sustituye las reglas del router (ADR-0049): aporta el componente `quality` de la puntuación.

## Decisiones

### D1. LinUCB alimenta el componente `quality` del router

El router ya combina `topic`, `quality`, `latency`, `memory`, `cost` y `switch`. Hoy `quality` sale de
un archivo estático (`NEXARO_ROUTER_QUALITY_FILE`) o vale 0,5. Con LinUCB activo, `quality` para cada
modelo candidato es su estimación UCB para el contexto de la petición, normalizada a 0–1.

**Paridad Rust–Python:** el crate `nexaro-router` ya recibe `quality` por temática como dato de entrada
(`crates/nexaro-router/src/lib.rs`). La estimación se calcula en Python antes de llamar a cualquiera de
los dos motores y ambos reciben el mismo valor, así que la paridad no se rompe.

### D2. Contexto, brazos y recompensa

- **Brazos:** modelos instalados que el router considera candidatos (respeta `max_params_b`).
- **Contexto (vector pequeño y explicable):** temática clasificada (one-hot de las 8), confianza de la
  clasificación, tramo de longitud del mensaje y presencia de código. Sin contenido del mensaje.
- **Recompensa:** valoración del usuario (`up` = 1, `down` = 0) y, si el motivo es `too_slow`, también
  penaliza la latencia. Las evaluaciones automáticas (incremento 2) pueden aportar recompensa con un
  peso configurable y registrado.
- Persistencia: matrices por brazo en una tabla nueva (número de migración asignado al fusionar,
  ADR-EAP-003). Coste por petición: O(d²) con d ≈ 12, despreciable frente a la inferencia.

### D3. Arranque en modo sombra (NEEDS_HUMAN)

**PROPUESTA:** LinUCB aprende desde el primer día, pero hasta que un brazo tenga un mínimo de
observaciones (por defecto 20, el mismo `MIN_SAMPLE` de ADR-0057) solo **registra** qué habría elegido.
Al superarlo, un administrador activa su efecto en el enrutado. Si el propietario prefiere que actúe
desde el primer día, se cambia la configuración (`NEXARO_LINUCB_MODE=shadow|active`), no el código.

### D4. Auditable y reversible

- Cada decisión registra: contexto, estimación por brazo, brazo elegido y si LinUCB cambió la elección
  de las reglas.
- Apagar LinUCB devuelve el router exactamente al comportamiento actual.
- Reiniciar el aprendizaje es una acción de administrador auditada.

### D5. Límites

- El feedback nunca modifica pesos de modelos. Solo cambia la estimación de selección.
- Ninguna valoración entra en un dataset de entrenamiento por esta vía: el flujo hacia entrenamiento
  pasa por validación y curación humana (ADR-TRAIN-001).
- `alpha` (exploración) es configurable y se registra con cada decisión.

## Trade-offs

- Con un único usuario, las estimaciones tendrán varianza alta durante semanas; el modo sombra lo
  contiene, pero no lo elimina.
- Una tabla y un parámetro de configuración más. Complejidad baja frente a su efecto.

## Consecuencias

- ADR-0057 sigue vigente en todo lo demás (privacidad del informe, ningún contenido de mensajes).
- La opción 1 de ADR-0057 («ajustar automáticamente») queda sustituida por esta ADR, con las
  condiciones de D3–D5.
