-- Fábrica de software, fase 1: encargos de clientes (ADR-0036). Ver postgresql/0020_factory.sql.
-- Un encargo es del usuario que lo crea (nadie más lo ve) y puede ir ligado a un proyecto y a la
-- propuesta en Writing, siempre del mismo propietario. Importes en céntimos y horas en
-- centésimas: enteros, sin redondeos de coma flotante. El IVA se guarda en cada encargo (puntos
-- básicos: 2100 = 21 %) para que un cambio de tipo no altere presupuestos ya hechos.
CREATE TABLE factory_engagements (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    client_name TEXT NOT NULL CHECK (length(client_name) BETWEEN 1 AND 120),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 160),
    brief TEXT NOT NULL DEFAULT '' CHECK (length(brief) <= 20000),
    status TEXT NOT NULL DEFAULT 'brief' CHECK (status IN
        ('brief', 'requisitos', 'presupuesto', 'propuesta', 'en_curso', 'entregado', 'cancelado')),
    hourly_rate_cents INTEGER NOT NULL DEFAULT 0 CHECK (hourly_rate_cents BETWEEN 0 AND 100000000),
    contingency_pct INTEGER NOT NULL DEFAULT 10 CHECK (contingency_pct BETWEEN 0 AND 100),
    vat_bp INTEGER NOT NULL CHECK (vat_bp BETWEEN 0 AND 10000),
    proposal_document_id TEXT REFERENCES writing_documents(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_factory_engagements_owner ON factory_engagements(owner_user_id, updated_at);

CREATE TABLE factory_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    engagement_id TEXT NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('funcional', 'no_funcional', 'supuesto', 'pregunta')),
    text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 1000),
    origin TEXT NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (engagement_id, position)
);

CREATE TABLE factory_work_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    engagement_id TEXT NOT NULL REFERENCES factory_engagements(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    phase TEXT NOT NULL CHECK (length(phase) BETWEEN 1 AND 80),
    description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 300),
    hours_x100 INTEGER NOT NULL CHECK (hours_x100 BETWEEN 1 AND 100000),
    origin TEXT NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (engagement_id, position)
);

-- Proyecto y propuesta, siempre del mismo propietario que el encargo.
CREATE TRIGGER factory_owner_insert BEFORE INSERT ON factory_engagements
WHEN (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.proposal_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents
        WHERE id = NEW.proposal_document_id AND owner_user_id = NEW.owner_user_id))
BEGIN
    SELECT RAISE(ABORT, 'factory_engagements: proyecto y propuesta deben ser del mismo propietario');
END;

CREATE TRIGGER factory_owner_update BEFORE UPDATE OF project_id, proposal_document_id, owner_user_id
ON factory_engagements
WHEN (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.proposal_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents
        WHERE id = NEW.proposal_document_id AND owner_user_id = NEW.owner_user_id))
BEGIN
    SELECT RAISE(ABORT, 'factory_engagements: proyecto y propuesta deben ser del mismo propietario');
END;
