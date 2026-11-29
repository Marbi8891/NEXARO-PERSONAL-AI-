-- Fábrica de software, fase 1 (ADR-0036). Mismas columnas y reglas que sqlite/0020_factory.sql.
CREATE TABLE factory_engagements (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    client_name text NOT NULL CHECK (length(client_name) BETWEEN 1 AND 120),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 160),
    brief text NOT NULL DEFAULT '' CHECK (length(brief) <= 20000),
    status text NOT NULL DEFAULT 'brief' CHECK (status IN
        ('brief', 'requisitos', 'presupuesto', 'propuesta', 'en_curso', 'entregado', 'cancelado')),
    hourly_rate_cents integer NOT NULL DEFAULT 0 CHECK (hourly_rate_cents BETWEEN 0 AND 100000000),
    contingency_pct integer NOT NULL DEFAULT 10 CHECK (contingency_pct BETWEEN 0 AND 100),
    vat_bp integer NOT NULL CHECK (vat_bp BETWEEN 0 AND 10000),
    proposal_document_id uuid REFERENCES writing_documents(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_factory_engagements_owner ON factory_engagements(owner_user_id, updated_at);

CREATE TABLE factory_requirements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    engagement_id uuid NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    position integer NOT NULL,
    kind text NOT NULL CHECK (kind IN ('funcional', 'no_funcional', 'supuesto', 'pregunta')),
    text text NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
    origin text NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (engagement_id, position)
);

CREATE TABLE factory_work_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    engagement_id uuid NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    position integer NOT NULL,
    phase text NOT NULL CHECK (length(phase) BETWEEN 1 AND 80),
    description text NOT NULL CHECK (length(description) BETWEEN 1 AND 300),
    hours_x100 integer NOT NULL CHECK (hours_x100 BETWEEN 1 AND 100000),
    origin text NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (engagement_id, position)
);

CREATE FUNCTION factory_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.project_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
       OR (NEW.proposal_document_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM writing_documents
            WHERE id = NEW.proposal_document_id AND owner_user_id = NEW.owner_user_id)) THEN
        RAISE EXCEPTION 'factory_engagements: proyecto y propuesta deben ser del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factory_owner
    BEFORE INSERT OR UPDATE OF project_id, proposal_document_id, owner_user_id
    ON factory_engagements FOR EACH ROW EXECUTE FUNCTION factory_owner();
