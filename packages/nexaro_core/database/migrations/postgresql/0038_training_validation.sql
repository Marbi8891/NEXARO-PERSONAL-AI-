-- NEXARO Training, incremento 4 (ADR-TRAIN-003). Par de sqlite/0038. Solo añade columnas.
ALTER TABLE training_dataset_versions
    ADD COLUMN quarantined integer NOT NULL DEFAULT 0 CHECK (quarantined >= 0),
    ADD COLUMN train_records integer NOT NULL DEFAULT 0 CHECK (train_records >= 0),
    ADD COLUMN val_records integer NOT NULL DEFAULT 0 CHECK (val_records >= 0),
    ADD COLUMN test_records integer NOT NULL DEFAULT 0 CHECK (test_records >= 0),
    ADD COLUMN validation_json text NOT NULL DEFAULT '{}',
    ADD COLUMN decided_by uuid REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN decided_at timestamptz;
