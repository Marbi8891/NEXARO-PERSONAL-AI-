-- Encargos de la Fábrica ligados a una organización (ADR-EAP-004 §7). Par de postgresql/0037.
-- Aditiva: el encargo sigue siendo de su propietario (owner_user_id decide quién lo ve) y la
-- organización es opcional. La necesita el motor de EAP para lanzar ejecuciones sobre el encargo.
-- Relleno: solo si el propietario pertenece, activo, a una única organización activa (el espacio
-- «Personal» de ADR-0035 o su única organización). Con varias o ninguna se queda en NULL: no se
-- adivina.
ALTER TABLE factory_engagements
    ADD COLUMN organization_id TEXT REFERENCES organizations(id) ON DELETE SET NULL;

UPDATE factory_engagements SET organization_id = (
    SELECT m.organization_id FROM memberships m JOIN organizations o ON o.id = m.organization_id
    WHERE m.user_id = factory_engagements.owner_user_id
      AND m.status = 'active' AND o.status = 'active'
)
WHERE (
    SELECT COUNT(*) FROM memberships m JOIN organizations o ON o.id = m.organization_id
    WHERE m.user_id = factory_engagements.owner_user_id
      AND m.status = 'active' AND o.status = 'active'
) = 1;

CREATE INDEX idx_factory_engagements_org ON factory_engagements(organization_id, updated_at);

-- La organización ha de ser una a la que el propietario pertenece (en cualquier estado: suspender
-- una pertenencia no debe impedir editar el encargo; lanzar ejecuciones ya exige permiso activo).
CREATE TRIGGER factory_org_insert BEFORE INSERT ON factory_engagements
WHEN NEW.organization_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM memberships
    WHERE organization_id = NEW.organization_id AND user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'factory_engagements: el propietario no pertenece a la organización');
END;

CREATE TRIGGER factory_org_update BEFORE UPDATE OF organization_id, owner_user_id
ON factory_engagements
WHEN NEW.organization_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM memberships
    WHERE organization_id = NEW.organization_id AND user_id = NEW.owner_user_id)
BEGIN
    SELECT RAISE(ABORT, 'factory_engagements: el propietario no pertenece a la organización');
END;
