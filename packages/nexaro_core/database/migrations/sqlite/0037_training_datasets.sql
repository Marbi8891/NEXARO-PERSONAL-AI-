-- NEXARO Training, incremento 3 (ADR-TRAIN-001 D1/D5). Par de postgresql/0037. Solo añade tablas.
-- Plataforma, no organización: solo un administrador gestiona datasets. Los datos viven en el
-- volumen de entrenamiento; aquí solo metadatos (hash, recuentos, ruta relativa).
CREATE TABLE training_sources (
    id TEXT PRIMARY KEY CHECK (length(id) BETWEEN 1 AND 80),
    name TEXT NOT NULL,
    kind TEXT NOT NULL
        CHECK (kind IN ('reference', 'documentation', 'platform', 'dataset', 'base_model')),
    license TEXT NOT NULL,
    commercial_use TEXT NOT NULL
        CHECK (commercial_use IN ('yes', 'yes_with_conditions', 'no', 'unknown')),
    intended_use TEXT NOT NULL CHECK (intended_use IN ('training', 'rag', 'eval', 'base_model')),
    status TEXT NOT NULL CHECK (status IN ('approved', 'quarantine', 'rejected')),
    areas TEXT NOT NULL DEFAULT '[]',
    catalog_version INTEGER NOT NULL CHECK (catalog_version >= 1),
    synced_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE training_datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK (length(name) BETWEEN 1 AND 120),
    area TEXT NOT NULL CHECK (length(area) BETWEEN 1 AND 40),
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 2000),
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Una versión es inmutable: el fichero se identifica por su SHA-256 y no se importa dos veces.
-- `status` ya admite los estados de los incrementos 4 (cuarentena) y 6 (registro), para no
-- reconstruir la tabla en SQLite al ampliarlos.
CREATE TABLE training_dataset_versions (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES training_datasets(id),
    version INTEGER NOT NULL CHECK (version >= 1),
    source_id TEXT NOT NULL REFERENCES training_sources(id),
    source_license TEXT NOT NULL,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    records INTEGER NOT NULL CHECK (records > 0),
    duplicates INTEGER NOT NULL CHECK (duplicates >= 0),
    rejected INTEGER NOT NULL CHECK (rejected >= 0),
    size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
    storage_path TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'quarantine', 'approved', 'rejected', 'archived')),
    created_by TEXT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (dataset_id, version),
    UNIQUE (dataset_id, sha256)
);
