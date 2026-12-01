"""The database guards for the asset (PPE) and schedule lines also accept a current Finance Lead's role for preparation.

Stored grants are unchanged. A user holding a current lead membership as finance-lead in the same organisation (tenant and
synthetic flag) as the project is accepted when every requested action is a preparation, capture, run or read action in
FINANCE_LEAD_ACTIONS. Review, decision, policy, publishing and approval actions stay with stored grants.
"""
from django.db import migrations

# Frozen copy of the finance-lead actions allowed here: LEAD_ACTIONS['finance-lead'] as the guards are called with them.
# tests/test_finance_lead_guards.py compares this list with the live set so that any drift fails a test.
FINANCE_LEAD_ACTIONS = (
    'case.read', 'evidence.add', 'factory.execute', 'factory.read', 'factory.start', 'finance.billing.prepare',
    'finance.calculate', 'finance.read', 'ppe.capture', 'ppe.prepare', 'ppe.read', 'ppe.report', 'schedules.prepare',
    'schedules.read',
)
FUNCTIONS = ('psl_ppe_grants', 'psl_schedules_grants')

STORED = """
 SELECT EXISTS(SELECT 1 FROM auth_user WHERE id=uid AND is_active)
  AND NOT EXISTS(SELECT 1 FROM unnest(actions) required(action_name) WHERE NOT EXISTS(
   SELECT 1 FROM identity_grant g WHERE g.case_id=cid AND g.user_id=uid AND g.action=required.action_name AND g.active))"""

ROLE = """
 SELECT (""" + STORED.strip().removeprefix('SELECT ') + """)
  OR (EXISTS(SELECT 1 FROM auth_user WHERE id=uid AND is_active)
   AND actions <@ ARRAY[%s]::text[]
   AND EXISTS(SELECT 1 FROM core_case home
    JOIN core_case assigned ON assigned.tenant=home.tenant AND assigned.synthetic=home.synthetic AND assigned.kind='project'
    JOIN identity_staffmembership membership ON membership.case_id=assigned.id
    WHERE home.id=cid AND home.kind='project' AND membership.user_id=uid AND membership.active
     AND membership.mode='lead' AND membership.role='finance-lead'))"""


def definition(name, body):
    return (f'CREATE OR REPLACE FUNCTION {name}(cid uuid, uid bigint, actions text[]) RETURNS boolean '
            f'LANGUAGE sql STABLE AS $$' + body + ';\n$$;')


def forwards(apps, schema_editor):
    listed = ','.join(f"'{action}'" for action in FINANCE_LEAD_ACTIONS)
    for name in FUNCTIONS:
        schema_editor.execute(definition(name, ROLE % listed), params=None)


def backwards(apps, schema_editor):
    for name in FUNCTIONS:
        schema_editor.execute(definition(name, STORED), params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0104_leadership_current_information'), ('identity', '0021_current_pmo_direct_planning')]
    operations = [migrations.RunPython(forwards, backwards)]
