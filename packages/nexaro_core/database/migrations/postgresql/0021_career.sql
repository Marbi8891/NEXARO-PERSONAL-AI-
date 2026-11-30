-- Career Assistant, fase 1 (ADR-0037). Par de sqlite/0021_career.sql: mismas tablas y columnas.
-- JSON en jsonb (lo valida el propio tipo); fechas de experiencia en texto 'AAAA-MM'.
CREATE TABLE career_profiles (
    owner_user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    full_name text NOT NULL DEFAULT '' CHECK (length(full_name) <= 120),
    headline text NOT NULL DEFAULT '' CHECK (length(headline) <= 160),
    summary text NOT NULL DEFAULT '' CHECK (length(summary) <= 3000),
    location text NOT NULL DEFAULT '' CHECK (length(location) <= 120),
    phone text NOT NULL DEFAULT '' CHECK (length(phone) <= 40),
    email text NOT NULL DEFAULT '' CHECK (length(email) <= 254),
    links jsonb NOT NULL DEFAULT '[]',
    desired_roles jsonb NOT NULL DEFAULT '[]',
    sectors jsonb NOT NULL DEFAULT '[]',
    max_distance_km integer CHECK (max_distance_km IS NULL OR max_distance_km BETWEEN 0 AND 20000),
    accepts_remote boolean NOT NULL DEFAULT true,
    accepts_hybrid boolean NOT NULL DEFAULT true,
    accepts_onsite boolean NOT NULL DEFAULT true,
    min_salary_cents integer CHECK (min_salary_cents IS NULL OR min_salary_cents BETWEEN 0 AND 100000000),
    workday text NOT NULL DEFAULT '' CHECK (length(workday) <= 80),
    contract_types jsonb NOT NULL DEFAULT '[]',
    availability text NOT NULL DEFAULT '' CHECK (length(availability) <= 120),
    has_driving_licence boolean,
    has_vehicle boolean,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE career_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN
        ('experience', 'education', 'certification', 'skill', 'language', 'project')),
    title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
    organization text NOT NULL DEFAULT '' CHECK (length(organization) <= 200),
    start_month text CHECK (start_month IS NULL OR start_month ~ '^[12][0-9]{3}-[01][0-9]$'),
    end_month text CHECK (end_month IS NULL OR end_month ~ '^[12][0-9]{3}-[01][0-9]$'),
    status text CHECK (status IS NULL OR status IN
        ('completed', 'in_progress', 'in_preparation', 'obtained', 'active', 'archived')),
    level text CHECK (level IS NULL OR level IN
        ('basic', 'intermediate', 'advanced', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'native')),
    category text NOT NULL DEFAULT '' CHECK (length(category) <= 60),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 4000),
    details jsonb NOT NULL DEFAULT '{}',
    related_item_id bigint REFERENCES career_items(id) ON DELETE SET NULL,
    position integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (end_month IS NULL OR start_month IS NULL OR end_month >= start_month)
);
CREATE INDEX idx_career_items_owner ON career_items(owner_user_id, kind, position);

CREATE TABLE career_offers (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source text NOT NULL CHECK (source IN ('paste', 'manual', 'url', 'file', 'jobradar')),
    url text CHECK (url IS NULL OR length(url) <= 2000),
    file_id uuid,
    raw_text text NOT NULL CHECK (length(raw_text) BETWEEN 1 AND 60000),
    sha256 text NOT NULL CHECK (length(sha256) = 64),
    company text NOT NULL DEFAULT '' CHECK (length(company) <= 200),
    title text NOT NULL DEFAULT '' CHECK (length(title) <= 200),
    location text NOT NULL DEFAULT '' CHECK (length(location) <= 200),
    sector text NOT NULL DEFAULT '' CHECK (length(sector) <= 120),
    modality text CHECK (modality IS NULL OR modality IN ('remote', 'hybrid', 'onsite')),
    contract_type text NOT NULL DEFAULT '' CHECK (length(contract_type) <= 80),
    workday text NOT NULL DEFAULT '' CHECK (length(workday) <= 80),
    salary_min_cents integer CHECK (salary_min_cents IS NULL OR salary_min_cents >= 0),
    salary_max_cents integer CHECK (salary_max_cents IS NULL OR salary_max_cents >= 0),
    requires_vehicle boolean,
    extracted_model text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, sha256),
    CHECK (salary_max_cents IS NULL OR salary_min_cents IS NULL OR salary_max_cents >= salary_min_cents)
);

CREATE TABLE career_offer_requirements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    offer_id uuid NOT NULL REFERENCES career_offers(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position BETWEEN 1 AND 200),
    importance text NOT NULL CHECK (importance IN ('obligatorio', 'valorable')),
    category text NOT NULL CHECK (category IN
        ('formacion', 'experiencia', 'tecnica', 'personal', 'idioma', 'herramienta', 'condicion', 'otro')),
    text text NOT NULL CHECK (length(text) BETWEEN 1 AND 500),
    origin text NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (offer_id, position)
);

CREATE TABLE career_applications (
    id uuid PRIMARY KEY,
    owner_user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    offer_id uuid NOT NULL REFERENCES career_offers(id) ON DELETE CASCADE,
    project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
    status text NOT NULL DEFAULT 'pendiente_analisis' CHECK (status IN (
        'detectada', 'pendiente_analisis', 'analizada', 'cv_preparado', 'candidatura_preparada',
        'aplicada', 'entrevista', 'segunda_entrevista', 'oferta_recibida', 'rechazada',
        'descartada', 'cerrada')),
    applied_on date,
    follow_up_on date,
    expected_salary_cents integer CHECK (expected_salary_cents IS NULL OR expected_salary_cents >= 0),
    next_step text NOT NULL DEFAULT '' CHECK (length(next_step) <= 300),
    notes text NOT NULL DEFAULT '' CHECK (length(notes) <= 10000),
    cv_document_id uuid REFERENCES writing_documents(id) ON DELETE SET NULL,
    letter_document_id uuid REFERENCES writing_documents(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (owner_user_id, offer_id)
);
CREATE INDEX idx_career_applications_owner ON career_applications(owner_user_id, status, updated_at);

CREATE TABLE career_matches (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
    algorithm_version integer NOT NULL,
    overall integer NOT NULL CHECK (overall BETWEEN 0 AND 100),
    breakdown jsonb NOT NULL,
    requirements jsonb NOT NULL,
    recommendation text NOT NULL CHECK (recommendation IN
        ('aplicar_ya', 'aplicar_con_cv_adaptado', 'aplicar_si_interes', 'no_priorizar')),
    model text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_career_matches_application ON career_matches(application_id, created_at);

CREATE TABLE career_application_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id uuid NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
    from_status text,
    to_status text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX idx_career_events_application ON career_application_events(application_id, created_at);

CREATE FUNCTION career_application_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM career_offers WHERE id = NEW.offer_id AND owner_user_id = NEW.owner_user_id)
       OR (NEW.project_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
       OR (NEW.cv_document_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM writing_documents WHERE id = NEW.cv_document_id AND owner_user_id = NEW.owner_user_id))
       OR (NEW.letter_document_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM writing_documents WHERE id = NEW.letter_document_id AND owner_user_id = NEW.owner_user_id)) THEN
        RAISE EXCEPTION 'career_applications: oferta, proyecto y documentos deben ser del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER career_application_owner
    BEFORE INSERT OR UPDATE OF offer_id, project_id, cv_document_id, letter_document_id, owner_user_id
    ON career_applications FOR EACH ROW EXECUTE FUNCTION career_application_owner();

CREATE FUNCTION career_item_related_owner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.related_item_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM career_items WHERE id = NEW.related_item_id AND owner_user_id = NEW.owner_user_id) THEN
        RAISE EXCEPTION 'career_items: el elemento relacionado debe ser del mismo propietario';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER career_item_related_owner
    BEFORE INSERT OR UPDATE OF related_item_id, owner_user_id
    ON career_items FOR EACH ROW EXECUTE FUNCTION career_item_related_owner();
