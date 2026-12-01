"""The ledger line's source capture also passes the database guard through a current Finance Lead's role.

Same rule as 0105 (current finance-lead membership in the project's organisation, every requested action in a frozen
list); the list gains `ledger.read` and `ledger.capture`. Verification and review (`ledger.verify`, `ledger.review`) stay
with stored grants.
"""
from importlib import import_module

from django.db import migrations

PREVIOUS = import_module('apps.workflows.migrations.0105_finance_lead_role_guards')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PREVIOUS.FINANCE_LEAD_ACTIONS) | {'ledger.capture', 'ledger.read'}))


def install(actions, schema_editor):
    listed = ','.join(f"'{action}'" for action in actions)
    for name in PREVIOUS.FUNCTIONS:
        schema_editor.execute(PREVIOUS.definition(name, PREVIOUS.ROLE % listed), params=None)


def forwards(apps, schema_editor):
    install(FINANCE_LEAD_ACTIONS, schema_editor)


def backwards(apps, schema_editor):
    install(PREVIOUS.FINANCE_LEAD_ACTIONS, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0105_finance_lead_role_guards')]
    operations = [migrations.RunPython(forwards, backwards)]
