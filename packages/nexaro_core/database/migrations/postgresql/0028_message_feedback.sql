-- NEXARO Intelligence, fase 1 (ADR-0057). Mismas columnas y reglas que
-- sqlite/0026_message_feedback.sql.
ALTER TABLE messages ADD COLUMN model text;

CREATE TABLE message_feedback (
    message_id bigint PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating smallint NOT NULL CHECK (rating IN (-1, 1)),
    reason text CHECK (
        reason IS NULL OR reason IN
            ('incorrect', 'incomplete', 'ignored_instructions', 'unsafe', 'too_slow', 'other')
    ),
    model text CHECK (model IS NULL OR length(model) <= 200),
    agent text CHECK (agent IS NULL OR length(agent) <= 120),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (rating = -1 OR reason IS NULL)
);
CREATE INDEX idx_message_feedback_model ON message_feedback(model, created_at);
CREATE INDEX idx_message_feedback_user ON message_feedback(user_id);

-- Solo respuestas del asistente de una conversación propia; mensaje y autor inmutables.
CREATE FUNCTION message_feedback_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND (NEW.message_id, NEW.user_id) IS DISTINCT FROM
                            (OLD.message_id, OLD.user_id) THEN
        RAISE EXCEPTION 'message_feedback: el mensaje y el autor no se pueden cambiar';
    END IF;
    IF TG_OP = 'INSERT' AND NOT EXISTS (
        SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
        WHERE m.id = NEW.message_id AND m.role = 'assistant' AND c.user_id = NEW.user_id
    ) THEN
        RAISE EXCEPTION 'message_feedback: respuesta del asistente de una conversación propia';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER message_feedback_guard
    BEFORE INSERT OR UPDATE ON message_feedback
    FOR EACH ROW EXECUTE FUNCTION message_feedback_guard();
