-- Consentimiento explícito para recuerdos útiles por conversación.
-- Las conversaciones existentes quedan desactivadas por defecto.
ALTER TABLE conversations
    ADD COLUMN memory_consent INTEGER NOT NULL DEFAULT 0 CHECK (memory_consent IN (0, 1));
