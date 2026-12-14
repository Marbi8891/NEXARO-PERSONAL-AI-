-- Encargos de la Fábrica ligados a una organización (ADR-EAP-004 §7). Par de sqlite/0037.
-- Aditiva y con el mismo relleno: solo si el propietario pertenece, activo, a una única
-- organización activa. La tabla sigue sin RLS: la decide owner_user_id, como en 0020.
ALTER TABLE factory_engagements
    ADD COLUMN organization_id uuid REFERENCES organizations(id) ON DELETE SET NULL;

UPDATE factory_engagements e SET organization_id = single.organization_id
FROM (
    SELECT m.user_id, min(m.organization_id::text)::uuid AS organization_id
    FROM memberships m JOIN organizations o ON o.id = m.organization_id
    WHERE m.status = 'active' AND o.status = 'active'
    GROUP BY m.user_id
    HAVING count(*) = 1
) AS single
WHERE single.user_id = e.owner_user_id;

CREATE INDEX idx_factory_engagements_org ON factory_engagements(organization_id, updated_at);

CREATE FUNCTION factory_organization() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.organization_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM memberships
            WHERE organization_id = NEW.organization_id AND user_id = NEW.owner_user_id) THEN
        RAISE EXCEPTION 'factory_engagements: el propietario no pertenece a la organización';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factory_organization
    BEFORE INSERT OR UPDATE OF organization_id, owner_user_id
    ON factory_engagements FOR EACH ROW EXECUTE FUNCTION factory_organization();
