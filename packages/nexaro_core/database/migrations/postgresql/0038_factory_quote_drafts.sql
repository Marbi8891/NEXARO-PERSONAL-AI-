-- Borradores de presupuesto de la Fábrica (ADR-EAP-004, modo QUOTE). Par de sqlite/0038.
CREATE TABLE factory_quote_drafts (
    id uuid PRIMARY KEY,
    engagement_id uuid NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version >= 1),
    source text NOT NULL CHECK (source IN ('agent', 'user')),
    run_id uuid,
    model text CHECK (model IS NULL OR length(model) <= 120),
    requirements_json jsonb NOT NULL CHECK (length(requirements_json::text) <= 200000),
    work_items_json jsonb NOT NULL CHECK (length(work_items_json::text) <= 200000),
    checks_json jsonb NOT NULL CHECK (length(checks_json::text) <= 100000),
    digest text NOT NULL CHECK (length(digest) = 64),
    base_digest text NOT NULL CHECK (length(base_digest) = 64),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'applied', 'discarded')),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
    decided_at timestamptz,
    UNIQUE (engagement_id, version),
    CHECK ((status = 'draft') = (decided_at IS NULL))
);
CREATE INDEX idx_factory_quote_drafts_engagement ON factory_quote_drafts(engagement_id, version);

CREATE FUNCTION factory_quote_drafts_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status <> 'draft' OR NEW.status = 'draft'
       OR (to_jsonb(NEW) - 'status' - 'decided_by' - 'decided_at')
          IS DISTINCT FROM (to_jsonb(OLD) - 'status' - 'decided_by' - 'decided_at') THEN
        RAISE EXCEPTION 'factory_quote_drafts: un borrador no se modifica';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factory_quote_drafts_immutable BEFORE UPDATE ON factory_quote_drafts
    FOR EACH ROW EXECUTE FUNCTION factory_quote_drafts_immutable();
