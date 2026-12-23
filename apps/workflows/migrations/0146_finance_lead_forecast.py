"""The Finance Lead works the cash forecast through her role (design engineer, Dec 2026).

The Finance Lead branch of `psl_schedules_grants` (as 0144 left it) gains the forecast's station actions: saving a scenario
(`finance.forecast.capture`), its calculation (`finance.forecast.calculate`), recording an actual and matching it. The forecast guards
call that function for capture and calculate. Same rule as 0105: a current finance-lead membership in the project's organisation.
Stored grants and every other role are unchanged; publishing the forecast stays with stored grants.
"""
from importlib import import_module

from django.db import migrations

PRIOR = import_module('apps.workflows.migrations.0144_finance_lead_reviews_all')

FORECAST = ('finance.forecast.actual', 'finance.forecast.calculate', 'finance.forecast.capture', 'finance.forecast.match')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | set(FORECAST)))
SIGNATURE = 'psl_schedules_grants(uuid,bigint,text[])'


def forwards(apps, schema_editor):
    PRIOR.replace(schema_editor, SIGNATURE, PRIOR.listed(PRIOR.FINANCE_LEAD_ACTIONS), PRIOR.listed(FINANCE_LEAD_ACTIONS))


def backwards(apps, schema_editor):
    PRIOR.replace(schema_editor, SIGNATURE, PRIOR.listed(FINANCE_LEAD_ACTIONS), PRIOR.listed(PRIOR.FINANCE_LEAD_ACTIONS))


class Migration(migrations.Migration):
    dependencies = [('workflows', '0145_ledger_month_reading_finish')]
    operations = [migrations.RunPython(forwards, backwards)]
