# ADR-0057: Valoración de respuestas (NEXARO Intelligence, fase 1)

- **Estado:** Propuesta (PR draft pendiente de revisión)
- **Fecha:** 2026-12-13
- **Rama:** `feature/nexaro-capabilities-3.0`
- **Relacionado:** ADR-0014 (métricas de inferencia), ADR-0029 (atribución de uso), ADR-0032 y
  ADR-0049 (NEXARO Router), `docs/capabilities-3.0/README.md`

## Contexto

NEXARO mide latencia, tokens y coste por petición (`model_usage`) y el NEXARO Router elige modelo por
temática en cada turno (ADR-0049). Pero no existe ninguna señal de **calidad**: no hay forma de saber
si una respuesta fue útil ni de comparar modelos más allá de la velocidad. Además, `messages` no
guarda qué modelo respondió: con el router, el modelo cambia por turno y `conversations.model` solo
guarda la última elección explícita.

Sin esa señal, cualquier mejora posterior (búsqueda híbrida, cambios de reglas del router, agentes)
no se puede evaluar con datos propios.

## Opciones

| | Opción | Ventaja | Problema |
|---|---|---|---|
| A | Columna `rating` en `messages` | Sin tabla nueva | Mezcla opinión con contenido; sin autor ni fecha; reglas difíciles en BD |
| **B** | **Tabla `message_feedback` (1 por respuesta) + `messages.model`** | Reglas en BD (propiedad, solo respuestas, motivo cerrado), cascada al borrar, agregado barato | Una migración (v26) |
| C | Reutilizar `audit_events` | Sin esquema | La auditoría no es un almacén de producto; agregar sobre ella es caro y mezcla propósitos |

Sobre el contenido de la valoración:

| | Opción | Decisión |
|---|---|---|
| 1 | Texto libre («¿qué falló?») | **Descartada**: guardaría contenido del usuario sin necesidad y no se puede agregar |
| 2 | Motivo de una lista cerrada, solo con «no útil» | **Elegida** |

Sobre aprender de la valoración:

| | Opción | Decisión |
|---|---|---|
| 1 | Ajustar automáticamente los pesos del router | **Descartada** en esta fase: con pocas valoraciones de pocas personas es aprender del ruido, y un cambio silencioso de enrutado no es auditable |
| 2 | Informe agregado con umbral de muestra; la decisión de cambiar reglas es humana | **Elegida** |

## Decisión

**B + motivo cerrado + informe sin aprendizaje automático.**

- **Migración 26** (SQLite y PostgreSQL):
  - `messages.model`: modelo **servido** (el que respondió, no el pedido). NULL en mensajes antiguos
    y en negativas del guard.
  - `message_feedback`: `message_id` (PK, cascada), `user_id`, `rating` ∈ {-1, 1}, `reason` ∈
    {`incorrect`, `incomplete`, `ignored_instructions`, `unsafe`, `too_slow`, `other`} y solo con
    -1, copia de `model` y `agent`, fechas.
  - Triggers: solo respuestas del asistente de una conversación del mismo usuario; mensaje y autor
    inmutables. La base de datos repite las reglas del servicio.
- **API**
  - `PUT /api/messages/{id}/feedback` y `DELETE …/feedback`: sesión + `Origin` válido. Ajena, de
    usuario o inexistente: 404 idéntico. Claves de API: no (la valoración es de una persona).
  - `GET /api/admin/intelligence/feedback?days=1..365`: solo administradores. Por modelo y agente:
    útiles, no útiles, tasa, motivos y `enough_data` (≥ 20 valoraciones). Sin contenido ni usuarios.
  - El evento SSE `done` incluye `message_id`; `GET /api/conversations/{id}` devuelve `model` y
    `feedback` por mensaje (una sola consulta con `LEFT JOIN`, sin N+1).
- **Streaming:** la respuesta se guarda **antes** de emitir `done` para poder devolver su id. Es una
  escritura breve y síncrona sin punto de cancelación entre el INSERT y marcarla como guardada, así
  que el `finally` nunca la duplica (test `test_done_event_carries_the_saved_answer_id…`).
- **Auditoría:** `message.feedback` y `message.feedback_clear` con el id del mensaje; nunca la
  valoración ni el motivo (son opinión del usuario).
- **Interfaz:** botones «útil / no útil» bajo cada respuesta (con `aria-pressed`), motivos como
  botones al pulsar «no útil», pulsar otra vez quita la valoración. Pestaña «Calidad» en Control
  Center → IA y modelos (solo administradores).

## Trade-offs y consecuencias

- `+` Primera señal de calidad propia; base de la evaluación de recuperación (Knowledge) y de
  cualquier cambio de reglas del router.
- `+` Privacidad: sin texto libre; borrar una conversación borra sus valoraciones.
- `−` Guardar antes de `done` adelanta unos milisegundos la escritura respecto al último token. Si el
  cliente se desconecta justo después, la respuesta ya está guardada: es el mismo comportamiento
  que antes (también se guardaba al cancelar).
- `−` El informe no distingue tarea del router (`code`, `general`…): `model_usage` no guarda el id
  del mensaje. Se añadirá cuando haya volumen suficiente para que importe (UNKNOWN: cuándo).
- `−` La valoración es de la última versión de la opinión (`updated_at`): no hay historial de
  cambios de opinión. Suficiente para el agregado.

## Verificación

- `tests/unit/test_message_feedback_store.py`: reglas del servicio y de la BD, cascada, ventana.
- `tests/integration/test_message_feedback.py`: API, validación, auditoría sin opinión, cascada.
- `tests/security/test_feedback_isolation.py`: 404 indistinguible, informe solo admin y sin datos
  personales; rutas registradas en el inventario de `test_conversation_isolation.py`.
- `tests/integration/test_upgrade_paths.py`: actualización desde cada versión anterior.
- E2E (jsdom): valorar, motivo, persistencia, quitar; tarjeta de administración.
- **VERIFY:** `tests/integration/test_postgres_schema.py` no se ha podido ejecutar (sin `pgserver`
  para Python 3.13 en este entorno). El DDL de PostgreSQL está escrito, no ejecutado.
