from django.db import migrations


FORWARD = """
CREATE FUNCTION psl_local_policy_lifecycle() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE previous policy_policystate;
BEGIN
    PERFORM 1 FROM policy_configuration WHERE id = NEW.configuration_id FOR UPDATE;
    IF NOT FOUND OR EXISTS (SELECT 1 FROM policy_scopeversion WHERE configuration_id = NEW.configuration_id) THEN
        RAISE EXCEPTION 'A local, unfrozen policy configuration is required';
    END IF;
    SELECT * INTO previous FROM policy_policystate
        WHERE configuration_id = NEW.configuration_id ORDER BY id DESC LIMIT 1;
    IF NEW.id <= previous.id OR NOT COALESCE(
        (previous.id IS NULL AND NEW.state = 'draft')
        OR (previous.state = 'draft' AND NEW.state = 'validated')
        OR (previous.state = 'validated' AND NEW.state = 'active')
        OR (previous.state = 'active' AND NEW.state IN ('superseded', 'revoked')), FALSE)
    THEN RAISE EXCEPTION 'Invalid initial or successor local policy state'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER psl_local_lifecycle BEFORE INSERT ON policy_policystate
    FOR EACH ROW EXECUTE FUNCTION psl_local_policy_lifecycle();

CREATE TRIGGER psl_immutable BEFORE UPDATE OR DELETE ON policy_organisationruleset
    FOR EACH ROW EXECUTE FUNCTION psl_append_only();
CREATE FUNCTION psl_rule_set_home() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM core_case WHERE id = NEW.home_id AND kind = 'project'
        AND tenant = NEW.tenant AND synthetic = NEW.synthetic FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION 'Organisation rules require a matching project home'; END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER psl_rule_set_home BEFORE INSERT ON policy_organisationruleset
    FOR EACH ROW EXECUTE FUNCTION psl_rule_set_home();
CREATE FUNCTION psl_preserve_rule_home() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM policy_organisationruleset WHERE home_id = OLD.id) THEN
        RAISE EXCEPTION 'Organisation rule history requires the original home scope';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER psl_preserve_rule_home BEFORE UPDATE OF tenant, synthetic, kind ON core_case
    FOR EACH ROW WHEN (OLD.tenant IS DISTINCT FROM NEW.tenant OR OLD.synthetic IS DISTINCT FROM NEW.synthetic
                      OR OLD.kind IS DISTINCT FROM NEW.kind) EXECUTE FUNCTION psl_preserve_rule_home();
"""

REVERSE = """
DROP TRIGGER psl_preserve_rule_home ON core_case;
DROP FUNCTION psl_preserve_rule_home();
DROP TRIGGER psl_rule_set_home ON policy_organisationruleset;
DROP FUNCTION psl_rule_set_home();
DROP TRIGGER psl_immutable ON policy_organisationruleset;
DROP TRIGGER psl_local_lifecycle ON policy_policystate;
DROP FUNCTION psl_local_policy_lifecycle();
"""


class Migration(migrations.Migration):
    dependencies = [('policy', '0035_phase2_policy_state_indexes'), ('core', '0002_append_only_history')]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
