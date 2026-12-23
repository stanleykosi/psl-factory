"""The Finance Lead works the cash forecast through her role (design engineer, Dec 2026).

The Finance Lead branch of `psl_schedules_grants` (as 0145 left it) gains the forecast's station actions: saving a scenario
(`finance.forecast.capture`), its calculation (`finance.forecast.calculate`), recording an actual and matching it. The forecast guards
call that function for capture and calculate. Same rule as 0105: a current finance-lead membership in the project's organisation.
Stored grants and every other role are unchanged; publishing the forecast stays with stored grants.
"""
from importlib import import_module

from django.db import migrations

PRIOR = import_module('apps.workflows.migrations.0145_ledger_month_reading_finish')
HELPERS = PRIOR.PRIOR  # 0144's frozen-list writer

FORECAST = ('finance.forecast.actual', 'finance.forecast.calculate', 'finance.forecast.capture', 'finance.forecast.match')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | set(FORECAST)))
SIGNATURE = 'psl_schedules_grants(uuid,bigint,text[])'


def forwards(apps, schema_editor):
    HELPERS.replace(schema_editor, SIGNATURE, HELPERS.listed(PRIOR.FINANCE_LEAD_ACTIONS), HELPERS.listed(FINANCE_LEAD_ACTIONS))


def backwards(apps, schema_editor):
    HELPERS.replace(schema_editor, SIGNATURE, HELPERS.listed(FINANCE_LEAD_ACTIONS), HELPERS.listed(PRIOR.FINANCE_LEAD_ACTIONS))


class Migration(migrations.Migration):
    dependencies = [('workflows', '0146_factory_attempt_one_terminal')]
    operations = [migrations.RunPython(forwards, backwards)]
