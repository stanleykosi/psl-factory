from django.db import migrations


NEW_GUARD = """
CREATE OR REPLACE FUNCTION psl_one_pmo_head() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    org text;
    is_synthetic boolean;
    scope text;
BEGIN
    IF NEW.active AND NEW.role='pmo-lead' AND NEW.mode='lead' THEN
        SELECT tenant, synthetic INTO STRICT org, is_synthetic FROM core_case WHERE id=NEW.case_id FOR SHARE;
        scope := CASE WHEN is_synthetic THEN 'synthetic' ELSE 'operational' END;
        PERFORM pg_advisory_xact_lock(hashtextextended('psl-pmo-head:' || org || ':' || scope, 0));
        IF EXISTS (SELECT 1 FROM identity_staffmembership m JOIN core_case c ON c.id=m.case_id
                   WHERE c.tenant=org AND c.synthetic=is_synthetic AND m.active
                   AND m.role='pmo-lead' AND m.mode='lead'
                   AND m.user_id<>NEW.user_id AND m.id<>NEW.id) THEN
            RAISE EXCEPTION 'This % already has a PMO head',
                CASE WHEN is_synthetic THEN 'sample workspace' ELSE 'organisation' END USING ERRCODE='23505';
        END IF;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER psl_pmo_head_tenant ON core_case;
CREATE OR REPLACE FUNCTION psl_pmo_head_tenant_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM identity_staffmembership WHERE case_id=OLD.id AND active
               AND role='pmo-lead' AND mode='lead') THEN
        RAISE EXCEPTION 'Reassign the PMO head before changing this workspace organisation or classification';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER psl_pmo_head_tenant BEFORE UPDATE OF tenant, synthetic ON core_case
    FOR EACH ROW WHEN (OLD.tenant IS DISTINCT FROM NEW.tenant OR OLD.synthetic IS DISTINCT FROM NEW.synthetic)
    EXECUTE FUNCTION psl_pmo_head_tenant_guard();
"""

OLD_GUARD = """
LOCK TABLE core_case, identity_staffmembership IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
    IF EXISTS (
        SELECT c.tenant FROM identity_staffmembership m JOIN core_case c ON c.id=m.case_id
        WHERE m.active AND m.role='pmo-lead' AND m.mode='lead'
        GROUP BY c.tenant HAVING count(DISTINCT m.user_id)>1
    ) THEN
        RAISE EXCEPTION 'Reconcile operational and synthetic PMO heads before restoring tenant-wide uniqueness';
    END IF;
END $$;
DROP TRIGGER psl_pmo_head_tenant ON core_case;
CREATE OR REPLACE FUNCTION psl_pmo_head_tenant_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM identity_staffmembership WHERE case_id=OLD.id AND active
               AND role='pmo-lead' AND mode='lead') THEN
        RAISE EXCEPTION 'Reassign the PMO head before changing this workspace organisation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER psl_pmo_head_tenant BEFORE UPDATE OF tenant ON core_case
    FOR EACH ROW WHEN (OLD.tenant IS DISTINCT FROM NEW.tenant) EXECUTE FUNCTION psl_pmo_head_tenant_guard();
CREATE OR REPLACE FUNCTION psl_one_pmo_head() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE org text;
BEGIN
    IF NEW.active AND NEW.role='pmo-lead' AND NEW.mode='lead' THEN
        SELECT tenant INTO STRICT org FROM core_case WHERE id=NEW.case_id FOR SHARE;
        PERFORM pg_advisory_xact_lock(hashtextextended('psl-pmo-head:' || org, 0));
        IF EXISTS (SELECT 1 FROM identity_staffmembership m JOIN core_case c ON c.id=m.case_id
                   WHERE c.tenant=org AND m.active AND m.role='pmo-lead' AND m.mode='lead'
                   AND m.user_id<>NEW.user_id AND m.id<>NEW.id) THEN
            RAISE EXCEPTION 'This organisation already has a PMO head' USING ERRCODE='23505';
        END IF;
    END IF;
    RETURN NEW;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [('identity', '0025_finance_lead_invoice_grants')]
    operations = [migrations.RunSQL(NEW_GUARD, OLD_GUARD)]
