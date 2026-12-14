-- Borradores de presupuesto de la Fábrica (ADR-EAP-004, modo QUOTE). Par de postgresql/0038.
-- Un borrador es una propuesta inmutable de requisitos y desglose para un encargo: la crea el
-- agente de presupuestos (o el usuario) sin tocar el encargo. Aplicarlo copia su contenido al
-- encargo y solo lo hace una persona. Los importes no se guardan: se calculan siempre con la
-- tarifa, los imprevistos y el IVA del encargo (service.budget).
CREATE TABLE factory_quote_drafts (
    id TEXT PRIMARY KEY,
    engagement_id TEXT NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version >= 1),
    source TEXT NOT NULL CHECK (source IN ('agent', 'user')),
    run_id TEXT,
    model TEXT CHECK (model IS NULL OR length(model) <= 120),
    requirements_json TEXT NOT NULL CHECK (length(requirements_json) <= 200000),
    work_items_json TEXT NOT NULL CHECK (length(work_items_json) <= 200000),
    checks_json TEXT NOT NULL CHECK (length(checks_json) <= 100000),
    -- sha256 del contenido del borrador y del encargo cuando se creó (para no pisar cambios).
    digest TEXT NOT NULL CHECK (length(digest) = 64),
    base_digest TEXT NOT NULL CHECK (length(base_digest) = 64),
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'applied', 'discarded')),
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    decided_at TIMESTAMP,
    UNIQUE (engagement_id, version),
    CHECK ((status = 'draft') = (decided_at IS NULL))
);
CREATE INDEX idx_factory_quote_drafts_engagement ON factory_quote_drafts(engagement_id, version);

-- Inmutable: solo cambia el estado, una vez, de draft a applied o discarded.
CREATE TRIGGER factory_quote_drafts_immutable BEFORE UPDATE ON factory_quote_drafts
WHEN OLD.status <> 'draft' OR NEW.status = 'draft'
  OR NEW.id IS NOT OLD.id OR NEW.engagement_id IS NOT OLD.engagement_id
  OR NEW.version IS NOT OLD.version OR NEW.source IS NOT OLD.source
  OR NEW.run_id IS NOT OLD.run_id OR NEW.model IS NOT OLD.model
  OR NEW.requirements_json IS NOT OLD.requirements_json
  OR NEW.work_items_json IS NOT OLD.work_items_json OR NEW.checks_json IS NOT OLD.checks_json
  OR NEW.digest IS NOT OLD.digest OR NEW.base_digest IS NOT OLD.base_digest
  OR NEW.created_by IS NOT OLD.created_by OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'factory_quote_drafts: un borrador no se modifica');
END;
