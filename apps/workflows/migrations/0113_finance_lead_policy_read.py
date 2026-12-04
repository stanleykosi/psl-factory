"""Reading a project's rules passes the database guard through a current Finance Lead's role (read-only).

Same rule as 0105 (current finance-lead membership in the project's organisation, every requested action in a frozen
list); the list gains `policy.read` (decision of 4 Dec 2026: department leads read the organisation's rules in Setup,
read-only). Configuring and switching rules on (`policy.configure`, `policy.activate`) stay out of the list.
"""
from importlib import import_module

from django.db import migrations

PREVIOUS = import_module('apps.workflows.migrations.0107_finance_lead_invoice_draft')
BASE = import_module('apps.workflows.migrations.0106_finance_lead_ledger_capture')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PREVIOUS.FINANCE_LEAD_ACTIONS) | {'policy.read'}))


def forwards(apps, schema_editor):
    BASE.install(FINANCE_LEAD_ACTIONS, schema_editor)


def backwards(apps, schema_editor):
    BASE.install(PREVIOUS.FINANCE_LEAD_ACTIONS, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0112_staff_recorded_steps')]
    operations = [migrations.RunPython(forwards, backwards)]
