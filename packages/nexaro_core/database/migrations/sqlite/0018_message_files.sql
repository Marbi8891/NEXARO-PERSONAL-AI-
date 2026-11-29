-- Adjuntos del chat (ADR-0030, ampliación): qué archivos del almacenamiento común acompañaron a
-- cada mensaje. Ver postgresql/0018_message_files.sql.
-- Solo la referencia y lo que es propio del mensaje (orden, si entró en el contexto y cuántos
-- caracteres): nombre, tipo, tamaño y contenido siguen en `files` / `file_blobs`, sin copiarse.
-- Borrar el mensaje borra la referencia; borrar el archivo la conserva con `file_id` NULL para que
-- la conversación muestre «archivo eliminado» en vez de perder el hecho de que hubo un adjunto.
CREATE TABLE message_files (
    message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position BETWEEN 0 AND 9),
    file_id TEXT REFERENCES files(id) ON DELETE SET NULL,
    included INTEGER NOT NULL DEFAULT 1 CHECK (included IN (0, 1)),
    sent_chars INTEGER NOT NULL DEFAULT 0 CHECK (sent_chars >= 0),
    note TEXT CHECK (note IS NULL OR length(note) <= 200),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (message_id, position)
);
CREATE INDEX idx_message_files_file ON message_files(file_id);

-- Un mensaje solo puede referenciar archivos del dueño de su conversación.
CREATE TRIGGER message_files_owner BEFORE INSERT ON message_files
WHEN NEW.file_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM messages m
    JOIN conversations c ON c.id = m.conversation_id
    JOIN files f ON f.id = NEW.file_id AND f.owner_user_id = c.user_id
    WHERE m.id = NEW.message_id
)
BEGIN
    SELECT RAISE(ABORT, 'message_files.file_id debe ser un archivo del dueño de la conversación');
END;

CREATE TRIGGER message_files_owner_update BEFORE UPDATE OF file_id ON message_files
WHEN NEW.file_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM messages m
    JOIN conversations c ON c.id = m.conversation_id
    JOIN files f ON f.id = NEW.file_id AND f.owner_user_id = c.user_id
    WHERE m.id = NEW.message_id
)
BEGIN
    SELECT RAISE(ABORT, 'message_files.file_id debe ser un archivo del dueño de la conversación');
END;
