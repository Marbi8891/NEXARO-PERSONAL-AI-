-- NEXARO Intelligence, fase 1 (ADR-0052): valoración de respuestas. Ver
-- postgresql/0024_message_feedback.sql.
--
-- `messages.model`: modelo que realmente respondió (el servido, no el pedido; con el NEXARO Router
-- puede cambiar en cada turno). NULL en mensajes anteriores a esta migración y en negativas.
--
-- `message_feedback`: una valoración por respuesta, solo del dueño de la conversación. Sin texto
-- libre: el motivo es una categoría cerrada, así la tabla no guarda contenido del usuario. El
-- modelo y el agente se copian al valorar para que el agregado no dependa de consultas a
-- `messages`. Borrar el mensaje (o la conversación) borra su valoración.
ALTER TABLE messages ADD COLUMN model TEXT;

CREATE TABLE message_feedback (
    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK (rating IN (-1, 1)),
    reason TEXT CHECK (
        reason IS NULL OR reason IN
            ('incorrect', 'incomplete', 'ignored_instructions', 'unsafe', 'too_slow', 'other')
    ),
    model TEXT CHECK (model IS NULL OR length(model) <= 200),
    agent TEXT CHECK (agent IS NULL OR length(agent) <= 120),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    -- Un motivo solo acompaña a una valoración negativa.
    CHECK (rating = -1 OR reason IS NULL)
);
CREATE INDEX idx_message_feedback_model ON message_feedback(model, created_at);
CREATE INDEX idx_message_feedback_user ON message_feedback(user_id);

-- Solo se valoran respuestas del asistente y solo el dueño de la conversación.
CREATE TRIGGER message_feedback_owner_insert BEFORE INSERT ON message_feedback
WHEN NOT EXISTS (
    SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
    WHERE m.id = NEW.message_id AND m.role = 'assistant' AND c.user_id = NEW.user_id
)
BEGIN
    SELECT RAISE(ABORT, 'message_feedback: respuesta del asistente de una conversación propia');
END;

CREATE TRIGGER message_feedback_owner_update BEFORE UPDATE OF message_id, user_id
ON message_feedback
BEGIN
    SELECT RAISE(ABORT, 'message_feedback: el mensaje y el autor no se pueden cambiar');
END;
