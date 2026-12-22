from django.db import migrations


NEW_GUARD = """
CREATE OR REPLACE FUNCTION psl_client_workspace_link_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  earlier core_clientworkspacelink;
  origin core_evidence;
  facts jsonb;
  is_synthetic boolean;
BEGIN
  SELECT synthetic INTO is_synthetic FROM core_case WHERE id=NEW.case_id AND tenant=NEW.tenant AND kind='project' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Same-tenant project required for client link'; END IF;
  SELECT * INTO earlier FROM core_clientworkspacelink
  WHERE case_id=NEW.case_id ORDER BY number DESC LIMIT 1;
  SELECT * INTO origin FROM core_evidence WHERE id=NEW.evidence_id AND case_id=NEW.case_id
    AND kind='client_workspace_link' AND octet_length(body)<=16384 AND sha256=encode(sha256(convert_to(body,'UTF8')),'hex');
  IF NOT FOUND THEN RAISE EXCEPTION 'Exact original client link evidence required'; END IF;
  facts := origin.body::jsonb;
  IF jsonb_typeof(facts) IS DISTINCT FROM 'object' OR facts->>'schema' IS DISTINCT FROM 'psl/client-workspace-link/v1'
    OR facts->>'case' IS DISTINCT FROM NEW.case_id::text
    OR facts->'previous' IS DISTINCT FROM COALESCE(to_jsonb(earlier.id),'null'::jsonb)
    OR NEW.previous_id IS DISTINCT FROM earlier.id OR NEW.number<>COALESCE(earlier.number,0)+1
    OR NEW.reviewer_id=origin.created_by_id
    OR 3<>(SELECT COUNT(DISTINCT g.action) FROM identity_grant g JOIN auth_user u ON u.id=g.user_id AND u.is_active
           WHERE g.case_id=NEW.case_id AND g.user_id=origin.created_by_id AND g.active
             AND g.action IN ('case.read','finance.read','finance.billing.register'))
    OR 3<>(SELECT COUNT(DISTINCT g.action) FROM identity_grant g JOIN auth_user u ON u.id=g.user_id AND u.is_active
           WHERE g.case_id=NEW.case_id AND g.user_id=NEW.reviewer_id AND g.active
             AND g.action IN ('case.read','finance.read','policy.activate'))
  THEN RAISE EXCEPTION 'Exact client link predecessor and independent current authority required'; END IF;
  IF facts->>'action'='unlink' THEN
    IF earlier.coverage_id IS NULL OR NEW.coverage_id IS NOT NULL OR NEW.group_key<>'' OR NEW.client_label<>''
      OR facts-ARRAY['schema','case','previous','action']<>'{}'::jsonb
    THEN RAISE EXCEPTION 'Exact reviewed withdrawal of the current client link required'; END IF;
  ELSIF facts->>'action'='link' THEN
    IF facts-ARRAY['schema','case','previous','action','coverage','customer','issuer','reference','name']<>'{}'::jsonb
      OR COALESCE(facts->>'issuer','') !~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$'
      OR COALESCE(facts->>'reference','') !~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$'
      OR to_jsonb(NEW.client_label) IS DISTINCT FROM facts->'name' OR btrim(NEW.client_label)=''
      OR NEW.group_key IS DISTINCT FROM encode(sha256(convert_to(
          CASE WHEN is_synthetic
               THEN NEW.tenant||chr(31)||'synthetic'||chr(31)||(facts->>'issuer')||chr(31)||(facts->>'reference')
               ELSE NEW.tenant||chr(31)||(facts->>'issuer')||chr(31)||(facts->>'reference')
          END,'UTF8')),'hex')
      OR NOT EXISTS (SELECT 1 FROM finance_billingcoverage c WHERE c.id=NEW.coverage_id AND c.case_id=NEW.case_id
        AND facts->'coverage'=to_jsonb(c.id) AND facts->'customer'=to_jsonb(c.customer)
        AND NOT EXISTS (SELECT 1 FROM finance_billingcoverage n WHERE n.case_id=c.case_id AND n.reference=c.reference
          AND n.version>c.version))
    THEN RAISE EXCEPTION 'Exact current billing coverage and declared stable client identity required'; END IF;
  ELSE
    RAISE EXCEPTION 'Typed reviewed client link required';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION psl_client_workspace_link_case_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM core_clientworkspacelink WHERE case_id=OLD.id) THEN
    RAISE EXCEPTION 'Client link history prevents changing workspace organisation or classification';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER psl_client_workspace_link_case BEFORE UPDATE OF tenant, synthetic ON core_case
  FOR EACH ROW WHEN (OLD.tenant IS DISTINCT FROM NEW.tenant OR OLD.synthetic IS DISTINCT FROM NEW.synthetic)
  EXECUTE FUNCTION psl_client_workspace_link_case_guard();
"""

OLD_GUARD = """
DROP TRIGGER psl_client_workspace_link_case ON core_case;
DROP FUNCTION psl_client_workspace_link_case_guard();
CREATE OR REPLACE FUNCTION psl_client_workspace_link_insert() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  earlier core_clientworkspacelink;
  origin core_evidence;
  facts jsonb;
BEGIN
  PERFORM 1 FROM core_case WHERE id=NEW.case_id AND tenant=NEW.tenant AND kind='project' FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Same-tenant project required for client link'; END IF;
  SELECT * INTO earlier FROM core_clientworkspacelink
  WHERE case_id=NEW.case_id ORDER BY number DESC LIMIT 1;
  SELECT * INTO origin FROM core_evidence WHERE id=NEW.evidence_id AND case_id=NEW.case_id
    AND kind='client_workspace_link' AND octet_length(body)<=16384 AND sha256=encode(sha256(convert_to(body,'UTF8')),'hex');
  IF NOT FOUND THEN RAISE EXCEPTION 'Exact original client link evidence required'; END IF;
  facts := origin.body::jsonb;
  IF jsonb_typeof(facts) IS DISTINCT FROM 'object' OR facts->>'schema' IS DISTINCT FROM 'psl/client-workspace-link/v1'
    OR facts->>'case' IS DISTINCT FROM NEW.case_id::text
    OR facts->'previous' IS DISTINCT FROM COALESCE(to_jsonb(earlier.id),'null'::jsonb)
    OR NEW.previous_id IS DISTINCT FROM earlier.id OR NEW.number<>COALESCE(earlier.number,0)+1
    OR NEW.reviewer_id=origin.created_by_id
    OR 3<>(SELECT COUNT(DISTINCT g.action) FROM identity_grant g JOIN auth_user u ON u.id=g.user_id AND u.is_active
           WHERE g.case_id=NEW.case_id AND g.user_id=origin.created_by_id AND g.active
             AND g.action IN ('case.read','finance.read','finance.billing.register'))
    OR 3<>(SELECT COUNT(DISTINCT g.action) FROM identity_grant g JOIN auth_user u ON u.id=g.user_id AND u.is_active
           WHERE g.case_id=NEW.case_id AND g.user_id=NEW.reviewer_id AND g.active
             AND g.action IN ('case.read','finance.read','policy.activate'))
  THEN RAISE EXCEPTION 'Exact client link predecessor and independent current authority required'; END IF;
  IF facts->>'action'='unlink' THEN
    IF earlier.coverage_id IS NULL OR NEW.coverage_id IS NOT NULL OR NEW.group_key<>'' OR NEW.client_label<>''
      OR facts-ARRAY['schema','case','previous','action']<>'{}'::jsonb
    THEN RAISE EXCEPTION 'Exact reviewed withdrawal of the current client link required'; END IF;
  ELSIF facts->>'action'='link' THEN
    IF facts-ARRAY['schema','case','previous','action','coverage','customer','issuer','reference','name']<>'{}'::jsonb
      OR COALESCE(facts->>'issuer','') !~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$'
      OR COALESCE(facts->>'reference','') !~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$'
      OR to_jsonb(NEW.client_label) IS DISTINCT FROM facts->'name' OR btrim(NEW.client_label)=''
      OR NEW.group_key IS DISTINCT FROM encode(sha256(convert_to(
          NEW.tenant||chr(31)||(facts->>'issuer')||chr(31)||(facts->>'reference'),'UTF8')),'hex')
      OR NOT EXISTS (SELECT 1 FROM finance_billingcoverage c WHERE c.id=NEW.coverage_id AND c.case_id=NEW.case_id
        AND facts->'coverage'=to_jsonb(c.id) AND facts->'customer'=to_jsonb(c.customer)
        AND NOT EXISTS (SELECT 1 FROM finance_billingcoverage n WHERE n.case_id=c.case_id AND n.reference=c.reference
          AND n.version>c.version))
    THEN RAISE EXCEPTION 'Exact current billing coverage and declared stable client identity required'; END IF;
  ELSE
    RAISE EXCEPTION 'Typed reviewed client link required';
  END IF;
  RETURN NEW;
END $$;
"""


class Migration(migrations.Migration):
    dependencies = [('core', '0009_phase2_audit_indexes')]
    operations = [migrations.RunSQL(NEW_GUARD, OLD_GUARD)]
