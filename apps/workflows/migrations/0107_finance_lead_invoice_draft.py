"""Drafting a milestone invoice also passes the database guard through a current Finance Lead's role.

Same rule as 0105 (current finance-lead membership in the project's organisation, every requested action in a frozen
list); the list gains `finance.invoice.draft`, which the invoice obligation triggers check with the schedules guard.
Invoice review, issue and delivery (`finance.invoice.review`, `finance.invoice.issue`, `finance.invoice.deliver`) stay with
stored grants. `agent.finance` joins the role in Python only: no database guard is called with it.
"""
from importlib import import_module

from django.db import migrations

PREVIOUS = import_module('apps.workflows.migrations.0106_finance_lead_ledger_capture')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PREVIOUS.FINANCE_LEAD_ACTIONS) | {'finance.invoice.draft'}))


def forwards(apps, schema_editor):
    PREVIOUS.install(FINANCE_LEAD_ACTIONS, schema_editor)


def backwards(apps, schema_editor):
    PREVIOUS.install(PREVIOUS.FINANCE_LEAD_ACTIONS, schema_editor)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0106_finance_lead_ledger_capture')]
    operations = [migrations.RunPython(forwards, backwards)]
