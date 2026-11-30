-- Career Assistant (ADR-0037). Par de sqlite/0022_career_verification.sql.
ALTER TABLE career_items ADD COLUMN needs_verification boolean NOT NULL DEFAULT false;
ALTER TABLE career_profiles ADD COLUMN context_document_id uuid
    REFERENCES writing_documents(id) ON DELETE SET NULL;

CREATE FUNCTION career_profile_document() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.context_document_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM writing_documents
            WHERE id = NEW.context_document_id AND owner_user_id = NEW.owner_user_id) THEN
        RAISE EXCEPTION 'career_profiles: el documento de contexto debe ser del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER career_profile_document
    BEFORE INSERT OR UPDATE OF context_document_id, owner_user_id
    ON career_profiles FOR EACH ROW EXECUTE FUNCTION career_profile_document();
