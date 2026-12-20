-- NEXARO Training, incremento 4 (ADR-TRAIN-003). Par de postgresql/0038. Solo añade columnas.
-- Recuentos de cuarentena y del reparto train/val/test, resumen de la validación (recuentos por
-- tipo, nunca valores) y quién aprobó o rechazó la versión.
ALTER TABLE training_dataset_versions
    ADD COLUMN quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined >= 0);
ALTER TABLE training_dataset_versions
    ADD COLUMN train_records INTEGER NOT NULL DEFAULT 0 CHECK (train_records >= 0);
ALTER TABLE training_dataset_versions
    ADD COLUMN val_records INTEGER NOT NULL DEFAULT 0 CHECK (val_records >= 0);
ALTER TABLE training_dataset_versions
    ADD COLUMN test_records INTEGER NOT NULL DEFAULT 0 CHECK (test_records >= 0);
ALTER TABLE training_dataset_versions ADD COLUMN validation_json TEXT NOT NULL DEFAULT '{}';
ALTER TABLE training_dataset_versions
    ADD COLUMN decided_by TEXT REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE training_dataset_versions ADD COLUMN decided_at TIMESTAMP;
