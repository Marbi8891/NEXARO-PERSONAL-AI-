-- Career Assistant (ADR-0037): elementos del perfil pendientes de verificar y documento de
-- contexto profesional en Writing. Ver postgresql/0022_career_verification.sql.
-- Un elemento pendiente de verificar se guarda pero NUNCA sirve como evidencia en un análisis.
ALTER TABLE career_items ADD COLUMN needs_verification INTEGER NOT NULL DEFAULT 0
    CHECK (needs_verification IN (0, 1));
ALTER TABLE career_profiles ADD COLUMN context_document_id TEXT
    REFERENCES writing_documents(id) ON DELETE SET NULL;

-- El documento de contexto es siempre del mismo propietario que el perfil.
CREATE TRIGGER career_profile_document_insert BEFORE INSERT ON career_profiles
WHEN NEW.context_document_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM writing_documents
    WHERE id = NEW.context_document_id AND owner_user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'career_profiles: el documento de contexto debe ser del mismo propietario');
END;

CREATE TRIGGER career_profile_document_update BEFORE UPDATE OF context_document_id, owner_user_id
ON career_profiles
WHEN NEW.context_document_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM writing_documents
    WHERE id = NEW.context_document_id AND owner_user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'career_profiles: el documento de contexto debe ser del mismo propietario');
END;
