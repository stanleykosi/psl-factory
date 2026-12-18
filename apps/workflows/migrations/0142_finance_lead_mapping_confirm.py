"""Allow a current Finance Lead to confirm a QuickBooks-drafted account mapping source directly."""
from django.db import migrations


HELPER = """
CREATE OR REPLACE FUNCTION psl_mapping_finance_lead_current(
 cid uuid, uid bigint, purpose text, role_name text, authority jsonb
) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT purpose = 'source'
  AND role_name = 'Finance'
  AND authority ? 'mapping_finance_lead'
  AND EXISTS (
   SELECT 1 FROM identity_staffmembership m
   JOIN auth_user u ON u.id = m.user_id AND u.is_active
   JOIN core_case team ON team.id = m.case_id AND team.kind = 'project'
   JOIN core_case target ON target.id = cid AND target.kind = 'project'
    AND team.tenant = target.tenant AND team.synthetic = target.synthetic
   WHERE m.id::text = authority->>'mapping_finance_lead'
    AND m.user_id = uid
    AND m.active
    AND m.mode = 'lead'
    AND m.role = 'finance-lead'
  );
$$;
"""

CHECK = 'psl_mapping_finance_lead_current(r.case_id,r.actor_id,r.purpose,r.role,r.authority)'

REWRITES = (
    ('psl_schedules_finance_review_current(bigint)',
     "psl_schedules_grants(r.case_id,r.actor_id,ARRAY['finance.review'])",
     f"(psl_schedules_grants(r.case_id,r.actor_id,ARRAY['finance.review']) OR {CHECK})"),
    ('psl_schedules_finance_review_current(bigint)',
     'psl_schedules_role_current(r.case_id,r.actor_id,r.authority)',
     f'(psl_schedules_role_current(r.case_id,r.actor_id,r.authority) OR {CHECK})'),
    ('psl_ppe_finance_review_current(bigint)',
     "psl_ppe_grants(r.case_id,r.actor_id,ARRAY['finance.review'])",
     f"(psl_ppe_grants(r.case_id,r.actor_id,ARRAY['finance.review']) OR {CHECK})"),
    ('psl_ppe_finance_review_current(bigint)',
     'psl_ppe_role_current(r.case_id,r.actor_id,r.authority)',
     f'(psl_ppe_role_current(r.case_id,r.actor_id,r.authority) OR {CHECK})'),
)


def replace(schema_editor, signature, old, new):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
        definition = cursor.fetchone()[0]
    if definition.count(old) != 1:
        raise RuntimeError(f'Unexpected finance review guard clause in {signature}')
    schema_editor.execute(definition.replace(old, new), params=None)


def forwards(apps, schema_editor):
    schema_editor.execute(HELPER, params=None)
    for signature, old, new in REWRITES:
        replace(schema_editor, signature, old, new)


def backwards(apps, schema_editor):
    for signature, old, new in reversed(REWRITES):
        replace(schema_editor, signature, new, old)
    schema_editor.execute('DROP FUNCTION IF EXISTS psl_mapping_finance_lead_current(uuid,bigint,text,text,jsonb);', params=None)


class Migration(migrations.Migration):
    dependencies = [
        ('workflows', '0141_restore_change_and_workbook_guards'),
        ('identity', '0018_reuse_scoped_factory_approvals'),
    ]
    operations = [migrations.RunPython(forwards, backwards)]
