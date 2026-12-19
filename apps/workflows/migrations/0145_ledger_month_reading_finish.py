"""19 Dec 2026: the ledger line can finish on Chidi's month reading, approved by the Finance Lead.

Found on production (work 18, November 2026): the Finance Lead started the line, confirmed Chidi's month reading and was offered
Approve, but the line could not finish. Two database clauses disagreed with the application:

1. `psl_factory_ledger_read_current` required every observation to name one target transaction. Chidi's whole-month reading
   (apps/finance/month_books.py) has none by design: its lineage has no target either and its source reference is
   `quickbooks-month-<accounting period>`. Only that exact shape may now have no target; every other observation still needs one.
2. The Finance Lead branch of `psl_schedules_grants` (as 0144 left it) lacked `ledger.private.read`, which the Finance Lead's role
   holds (DEPARTMENT_READS['finance-lead'] in apps/identity/factory_access.py) and which the line's finish asks of whoever supplied
   the source. Nothing else is added.
"""
from importlib import import_module

from django.db import migrations

PRIOR = import_module('apps.workflows.migrations.0144_finance_lead_reviews_all')

FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | {'ledger.private.read'}))

MONTH_TARGET = ("OR x.payload->>'target_reference' IS NULL OR x.payload->>'incumbent_version' IS NULL",
                "OR (x.payload->>'target_reference' IS NULL AND NOT (l.payload->>'target_reference' IS NULL"
                " AND l.payload->>'source_reference'='quickbooks-month-'||(l.payload->>'accounting_period')))"
                " OR x.payload->>'incumbent_version' IS NULL")

REWRITES = (
    ('psl_schedules_grants(uuid,bigint,text[])', PRIOR.listed(PRIOR.FINANCE_LEAD_ACTIONS), PRIOR.listed(FINANCE_LEAD_ACTIONS)),
    ('psl_factory_ledger_read_current(bigint)', *MONTH_TARGET),
)


def forwards(apps, schema_editor):
    for signature, old, new in REWRITES:
        PRIOR.replace(schema_editor, signature, old, new)


def backwards(apps, schema_editor):
    for signature, old, new in reversed(REWRITES):
        PRIOR.replace(schema_editor, signature, new, old)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0144_finance_lead_reviews_all')]
    operations = [migrations.RunPython(forwards, backwards)]
