# NEXARO Learning Engine 1.0

## Alcance
Aprendizaje contextual LinUCB disjunto para reordenar candidatos ya autorizados por NEXARO Router. No crea un router paralelo ni guarda prompts o respuestas. Python conserva el plano de control; no se modifica Rust.

- Contexto: tarea, confianza de clasificación y señal de tarea mixta.
- Brazos: modelos ya filtrados por el router.
- Recompensa: rating explícito 1..5 normalizado a 0..1.
- Persistencia: SQLite y runner de migraciones existente.
- Autonomía: controlled; entrenar no activa la política.

## Flujo
1. El router existente clasifica, filtra y ordena candidatos.
2. Learning Engine guarda un decision_id y metadatos mínimos. En collecting/candidate/disabled devuelve el modelo del router.
3. El usuario envía POST /api/learning/feedback con decision_id y rating.
4. Un administrador consulta GET /api/admin/learning y ejecuta POST /api/admin/learning/train.
5. La política necesita cinco ratings y publicación explícita con POST /api/admin/learning/publish.
6. POST /api/admin/learning/disable vuelve al modelo del router.

## Privacidad y seguridad
Se almacenan user_id, tarea, vector numérico, candidatos, modelo base/seleccionado, rating y fechas. No se almacenan prompts, respuestas, historial ni adjuntos. Cada usuario solo puede valorar sus decisiones una vez. Las rutas administrativas exigen AdminUser y verifican Origin.

El motor no puede introducir candidatos: solo reordena los que el router ha declarado aptos. Preferencias y overrides conservan prioridad. Una política inválida provoca fallback al router.

## API
- POST /api/learning/feedback: { "decision_id": "...", "rating": 1..5 }.
- GET /api/admin/learning: estado y contadores.
- POST /api/admin/learning/train: crea una política candidata.
- POST /api/admin/learning/publish: activa la candidata si supera el mínimo.
- POST /api/admin/learning/disable: desactiva la política.

## Límites
La versión 1.0 aprende de valoraciones explícitas; no infiere calidad desde texto ni usa latencia/coste como recompensa. El endpoint de feedback queda disponible, pero los controles visuales de valoración en el chat quedan para una fase de frontend. No se añaden dependencias externas.

## Migración
SQLite 0024 crea learning_decisions y learning_policy. El runner existente crea una copia verificada antes de migrar una base con datos.
