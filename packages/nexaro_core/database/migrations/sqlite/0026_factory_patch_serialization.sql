-- Solo puede haber una aplicación activa por workspace, incluso con varias peticiones concurrentes.
CREATE UNIQUE INDEX idx_factory_patch_one_applying_per_workspace
    ON factory_patch_sets(workspace_id)
    WHERE status = 'applying';
