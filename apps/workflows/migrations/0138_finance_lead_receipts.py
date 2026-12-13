"""Cash receipt permissions and exact first verification of a previously unknown amount."""
from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0137_finance_lead_invoice_authority')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | {
    'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate',
}))

ASSIGNED = 'psl_schedules_role_current(base.case_id,NEW.actor_id,NEW.authority,role)'
LEAD = """(CASE WHEN NEW.authority ? 'cash_finance_lead' THEN role='Finance' AND EXISTS (
          SELECT 1 FROM identity_staffmembership m
          JOIN auth_user u ON u.id=m.user_id AND u.is_active
          JOIN core_case team ON team.id=m.case_id AND team.kind='project'
          JOIN core_case bill ON bill.id=base.case_id AND bill.kind='project'
           AND team.tenant=bill.tenant AND team.synthetic=bill.synthetic
          WHERE m.id::text=NEW.authority->>'cash_finance_lead' AND m.user_id=NEW.actor_id
           AND m.active AND m.mode='lead' AND m.role='finance-lead')
        ELSE psl_schedules_role_current(base.case_id,NEW.actor_id,NEW.authority,role) END)"""


def replace(schema_editor, name, old, new):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [name])
        definition = cursor.fetchone()[0]
    if definition.count(old) != 1:
        raise RuntimeError(f'Unexpected cash authority in {name}')
    schema_editor.execute(definition.replace(old, new), params=None)


def install(schema_editor, forward):
    def listed(actions):
        return ','.join(f"'{action}'" for action in actions)

    for name, old, new in (
        ('psl_schedules_grants(uuid,bigint,text[])', listed(PRIOR.FINANCE_LEAD_ACTIONS), listed(FINANCE_LEAD_ACTIONS)),
        ('psl_cash_first_reported_amount_lot_guard()', ASSIGNED, LEAD),
    ):
        replace(schema_editor, name, old if forward else new, new if forward else old)


def forwards(apps, schema_editor):
    install(schema_editor, True)


def backwards(apps, schema_editor):
    install(schema_editor, False)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0137_finance_lead_invoice_authority'), ('finance', '0087_cash_reported_amount')]
    operations = [migrations.RunPython(forwards, backwards)]
