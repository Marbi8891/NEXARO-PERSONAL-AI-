-- Adjuntos del chat (ADR-0030, ampliación). Mismas columnas y reglas que sqlite/0018_message_files.sql.
CREATE TABLE message_files (
    message_id bigint NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position BETWEEN 0 AND 9),
    file_id uuid REFERENCES files(id) ON DELETE SET NULL,
    included boolean NOT NULL DEFAULT true,
    sent_chars integer NOT NULL DEFAULT 0 CHECK (sent_chars >= 0),
    note text CHECK (note IS NULL OR length(note) <= 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (message_id, position)
);
CREATE INDEX idx_message_files_file ON message_files(file_id);

-- Un mensaje solo puede referenciar archivos del dueño de su conversación.
CREATE FUNCTION message_files_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.file_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        JOIN files f ON f.id = NEW.file_id AND f.owner_user_id = c.user_id
        WHERE m.id = NEW.message_id
    ) THEN
        RAISE EXCEPTION 'message_files.file_id debe ser un archivo del dueño de la conversación';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER message_files_owner
    BEFORE INSERT OR UPDATE OF file_id ON message_files
    FOR EACH ROW EXECUTE FUNCTION message_files_owner();
