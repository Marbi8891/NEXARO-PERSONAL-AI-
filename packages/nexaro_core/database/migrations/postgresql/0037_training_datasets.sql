-- NEXARO Training, incremento 3 (ADR-TRAIN-001 D1/D5). Par de sqlite/0037. Solo añade tablas.
-- Plataforma, no organización (sin RLS): solo un administrador gestiona datasets.
CREATE TABLE training_sources (
    id text PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 80),
    name text NOT NULL,
    kind text NOT NULL
        CHECK (kind IN ('reference', 'documentation', 'platform', 'dataset', 'base_model')),
    license text NOT NULL,
    commercial_use text NOT NULL
        CHECK (commercial_use IN ('yes', 'yes_with_conditions', 'no', 'unknown')),
    intended_use text NOT NULL CHECK (intended_use IN ('training', 'rag', 'eval', 'base_model')),
    status text NOT NULL CHECK (status IN ('approved', 'quarantine', 'rejected')),
    areas text NOT NULL DEFAULT '[]',
    catalog_version integer NOT NULL CHECK (catalog_version >= 1),
    synced_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE training_datasets (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 120),
    area text NOT NULL CHECK (length(area) BETWEEN 1 AND 40),
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE training_dataset_versions (
    id uuid PRIMARY KEY,
    dataset_id uuid NOT NULL REFERENCES training_datasets(id),
    version integer NOT NULL CHECK (version >= 1),
    source_id text NOT NULL REFERENCES training_sources(id),
    source_license text NOT NULL,
    sha256 text NOT NULL CHECK (length(sha256) = 64),
    records integer NOT NULL CHECK (records > 0),
    duplicates integer NOT NULL CHECK (duplicates >= 0),
    rejected integer NOT NULL CHECK (rejected >= 0),
    size_bytes bigint NOT NULL CHECK (size_bytes > 0),
    storage_path text NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'quarantine', 'approved', 'rejected', 'archived')),
    created_by uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (dataset_id, version),
    UNIQUE (dataset_id, sha256)
);
