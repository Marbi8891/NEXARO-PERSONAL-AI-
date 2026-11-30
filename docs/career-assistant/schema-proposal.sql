-- Career Assistant — PROPUESTA de migración 0021 (dialecto SQLite). NO se aplica: está fuera de
-- packages/nexaro_core/database/migrations a propósito hasta que se valide (AUDIT.md §8).
-- Al aprobarse se copia a sqlite/0021_career.sql y se escribe su par en postgresql/.
--
-- Todo es del usuario que lo crea (owner_user_id); lo ajeno no existe para la API (404).
-- Importes en céntimos (enteros). Fechas de experiencia en 'AAAA-MM' (texto) porque un CV no
-- tiene día y una fecha inventada (día 01) sería un dato falso.

-- Perfil: uno por usuario. Datos de contacto opcionales.
CREATE TABLE career_profiles (
    owner_user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL DEFAULT '' CHECK (length(full_name) <= 120),
    headline TEXT NOT NULL DEFAULT '' CHECK (length(headline) <= 160),
    summary TEXT NOT NULL DEFAULT '' CHECK (length(summary) <= 3000),
    location TEXT NOT NULL DEFAULT '' CHECK (length(location) <= 120),
    phone TEXT NOT NULL DEFAULT '' CHECK (length(phone) <= 40),
    email TEXT NOT NULL DEFAULT '' CHECK (length(email) <= 254),
    links TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(links) AND length(links) <= 4000),
    -- Preferencias laborales
    desired_roles TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(desired_roles)),
    sectors TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(sectors)),
    max_distance_km INTEGER CHECK (max_distance_km IS NULL OR max_distance_km BETWEEN 0 AND 20000),
    accepts_remote INTEGER NOT NULL DEFAULT 1 CHECK (accepts_remote IN (0, 1)),
    accepts_hybrid INTEGER NOT NULL DEFAULT 1 CHECK (accepts_hybrid IN (0, 1)),
    accepts_onsite INTEGER NOT NULL DEFAULT 1 CHECK (accepts_onsite IN (0, 1)),
    min_salary_cents INTEGER CHECK (min_salary_cents IS NULL OR min_salary_cents BETWEEN 0 AND 100000000),
    workday TEXT NOT NULL DEFAULT '' CHECK (length(workday) <= 80),
    contract_types TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(contract_types)),
    availability TEXT NOT NULL DEFAULT '' CHECK (length(availability) <= 120),
    has_driving_licence INTEGER CHECK (has_driving_licence IS NULL OR has_driving_licence IN (0, 1)),
    has_vehicle INTEGER CHECK (has_vehicle IS NULL OR has_vehicle IN (0, 1)),
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Elementos del perfil con un ID citable por el validador de veracidad (source_id).
-- `details` lleva los campos propios de cada tipo; se valida con Pydantic por `kind`.
CREATE TABLE career_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN
        ('experience', 'education', 'certification', 'skill', 'language', 'project')),
    title TEXT NOT NULL CHECK (length(title) BETWEEN 1 AND 200),     -- puesto, titulación, nombre
    organization TEXT NOT NULL DEFAULT '' CHECK (length(organization) <= 200), -- empresa, centro, emisor
    start_month TEXT CHECK (start_month IS NULL OR start_month GLOB '[12][0-9][0-9][0-9]-[01][0-9]'),
    end_month TEXT CHECK (end_month IS NULL OR end_month GLOB '[12][0-9][0-9][0-9]-[01][0-9]'),
    status TEXT CHECK (status IS NULL OR status IN
        ('completed', 'in_progress', 'in_preparation', 'obtained', 'active', 'archived')),
    level TEXT CHECK (level IS NULL OR level IN
        ('basic', 'intermediate', 'advanced', 'A1', 'A2', 'B1', 'B2', 'C1', 'C2', 'native')),
    category TEXT NOT NULL DEFAULT '' CHECK (length(category) <= 60),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 4000),
    details TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(details) AND length(details) <= 20000),
    related_item_id INTEGER REFERENCES career_items(id) ON DELETE SET NULL, -- competencia → experiencia/proyecto
    position INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CHECK (end_month IS NULL OR start_month IS NULL OR end_month >= start_month)
);
CREATE INDEX idx_career_items_owner ON career_items(owner_user_id, kind, position);

CREATE TABLE career_offers (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('paste', 'manual', 'url', 'file', 'jobradar')),
    url TEXT CHECK (url IS NULL OR length(url) <= 2000),
    file_id TEXT,                         -- almacenamiento común (ADR-0030), sin FK: puede borrarse
    raw_text TEXT NOT NULL CHECK (length(raw_text) BETWEEN 1 AND 60000), -- texto plano saneado
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    company TEXT NOT NULL DEFAULT '' CHECK (length(company) <= 200),
    title TEXT NOT NULL DEFAULT '' CHECK (length(title) <= 200),
    location TEXT NOT NULL DEFAULT '' CHECK (length(location) <= 200),
    sector TEXT NOT NULL DEFAULT '' CHECK (length(sector) <= 120),
    modality TEXT CHECK (modality IS NULL OR modality IN ('remote', 'hybrid', 'onsite')),
    contract_type TEXT NOT NULL DEFAULT '' CHECK (length(contract_type) <= 80),
    workday TEXT NOT NULL DEFAULT '' CHECK (length(workday) <= 80),
    salary_min_cents INTEGER CHECK (salary_min_cents IS NULL OR salary_min_cents >= 0),
    salary_max_cents INTEGER CHECK (salary_max_cents IS NULL OR salary_max_cents >= 0),
    requires_vehicle INTEGER CHECK (requires_vehicle IS NULL OR requires_vehicle IN (0, 1)),
    extracted_model TEXT,                 -- modelo que propuso la extracción (null si fue manual)
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (owner_user_id, sha256),
    CHECK (salary_max_cents IS NULL OR salary_min_cents IS NULL OR salary_max_cents >= salary_min_cents)
);

-- Un requisito por fila: se cita como R<position> en el mapeo.
CREATE TABLE career_offer_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id TEXT NOT NULL REFERENCES career_offers(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK (position BETWEEN 1 AND 200),
    importance TEXT NOT NULL CHECK (importance IN ('obligatorio', 'valorable')),
    category TEXT NOT NULL CHECK (category IN
        ('formacion', 'experiencia', 'tecnica', 'personal', 'idioma', 'herramienta', 'condicion', 'otro')),
    text TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 500),
    origin TEXT NOT NULL DEFAULT 'usuario' CHECK (origin IN ('ia', 'usuario')),
    UNIQUE (offer_id, position)
);

CREATE TABLE career_applications (
    id TEXT PRIMARY KEY,
    owner_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    offer_id TEXT NOT NULL REFERENCES career_offers(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'pendiente_analisis' CHECK (status IN (
        'detectada', 'pendiente_analisis', 'analizada', 'cv_preparado', 'candidatura_preparada',
        'aplicada', 'entrevista', 'segunda_entrevista', 'oferta_recibida', 'rechazada',
        'descartada', 'cerrada')),
    applied_on TEXT CHECK (applied_on IS NULL OR applied_on GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
    follow_up_on TEXT CHECK (follow_up_on IS NULL OR follow_up_on GLOB '[12][0-9][0-9][0-9]-[01][0-9]-[0-3][0-9]'),
    expected_salary_cents INTEGER CHECK (expected_salary_cents IS NULL OR expected_salary_cents >= 0),
    next_step TEXT NOT NULL DEFAULT '' CHECK (length(next_step) <= 300),
    notes TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 10000),
    cv_document_id TEXT REFERENCES writing_documents(id) ON DELETE SET NULL,
    letter_document_id TEXT REFERENCES writing_documents(id) ON DELETE SET NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (owner_user_id, offer_id)
);
CREATE INDEX idx_career_applications_owner ON career_applications(owner_user_id, status, updated_at);

-- Resultado del match. `requirements` guarda el veredicto por requisito y sus evidencias
-- (IDs de career_items ya comprobados en código); la puntuación la calcula matching.py.
CREATE TABLE career_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
    algorithm_version INTEGER NOT NULL,
    overall INTEGER NOT NULL CHECK (overall BETWEEN 0 AND 100),
    breakdown TEXT NOT NULL CHECK (json_valid(breakdown)),
    requirements TEXT NOT NULL CHECK (json_valid(requirements)),
    recommendation TEXT NOT NULL CHECK (recommendation IN
        ('aplicar_ya', 'aplicar_con_cv_adaptado', 'aplicar_si_interes', 'no_priorizar')),
    model TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_career_matches_application ON career_matches(application_id, created_at);

CREATE TABLE career_application_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id TEXT NOT NULL REFERENCES career_applications(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_career_events_application ON career_application_events(application_id, created_at);

-- Propietario coherente: la oferta, el proyecto y los documentos de Writing de una candidatura
-- son siempre de su mismo propietario (mismo criterio que factory_owner_*).
CREATE TRIGGER career_application_owner_insert BEFORE INSERT ON career_applications
WHEN NOT EXISTS (SELECT 1 FROM career_offers WHERE id = NEW.offer_id AND owner_user_id = NEW.owner_user_id)
  OR (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.cv_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents WHERE id = NEW.cv_document_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.letter_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents WHERE id = NEW.letter_document_id AND owner_user_id = NEW.owner_user_id))
BEGIN
    SELECT RAISE(ABORT, 'career_applications: oferta, proyecto y documentos deben ser del mismo propietario');
END;

CREATE TRIGGER career_application_owner_update
BEFORE UPDATE OF offer_id, project_id, cv_document_id, letter_document_id, owner_user_id
ON career_applications
WHEN NOT EXISTS (SELECT 1 FROM career_offers WHERE id = NEW.offer_id AND owner_user_id = NEW.owner_user_id)
  OR (NEW.project_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM projects WHERE id = NEW.project_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.cv_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents WHERE id = NEW.cv_document_id AND owner_user_id = NEW.owner_user_id))
  OR (NEW.letter_document_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM writing_documents WHERE id = NEW.letter_document_id AND owner_user_id = NEW.owner_user_id))
BEGIN
    SELECT RAISE(ABORT, 'career_applications: oferta, proyecto y documentos deben ser del mismo propietario');
END;

-- Una competencia solo puede apoyarse en un elemento del mismo propietario.
CREATE TRIGGER career_item_related_owner BEFORE INSERT ON career_items
WHEN NEW.related_item_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM career_items WHERE id = NEW.related_item_id AND owner_user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'career_items: el elemento relacionado debe ser del mismo propietario');
END;

CREATE TRIGGER career_item_related_owner_update BEFORE UPDATE OF related_item_id, owner_user_id ON career_items
WHEN NEW.related_item_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM career_items WHERE id = NEW.related_item_id AND owner_user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'career_items: el elemento relacionado debe ser del mismo propietario');
END;
