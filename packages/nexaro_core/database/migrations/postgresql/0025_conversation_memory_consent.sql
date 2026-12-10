-- Consentimiento explícito para recuerdos útiles por conversación.
-- Las conversaciones existentes quedan desactivadas por defecto.
ALTER TABLE conversations
    ADD COLUMN memory_consent boolean NOT NULL DEFAULT false;
