"""The ledger check's confirmation (`ledger.verify`) also passes the database guard through a current Finance Lead's role.

19 Dec 2026 (design engineer): the Finance Lead confirms ledger checks. Same rule as 0106 and 0138: only the Finance Lead
branch of `psl_schedules_grants` gains the one action. Review (`ledger.review`, `ledger.resolve_review`) stays with stored grants.
"""
from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0138_finance_lead_receipts')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | {'ledger.verify'}))


def install(schema_editor, forward):
    def listed(actions):
        return ','.join(f"'{action}'" for action in actions)

    old, new = listed(PRIOR.FINANCE_LEAD_ACTIONS), listed(FINANCE_LEAD_ACTIONS)
    if not forward:
        old, new = new, old
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', ['psl_schedules_grants(uuid,bigint,text[])'])
        definition = cursor.fetchone()[0]
    if definition.count(old) != 1:
        raise RuntimeError('Unexpected Finance Lead action list in psl_schedules_grants')
    schema_editor.execute(definition.replace(old, new), params=None)


def forwards(apps, schema_editor):
    install(schema_editor, True)


def backwards(apps, schema_editor):
    install(schema_editor, False)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0142_finance_lead_mapping_confirm')]
    operations = [migrations.RunPython(forwards, backwards)]
