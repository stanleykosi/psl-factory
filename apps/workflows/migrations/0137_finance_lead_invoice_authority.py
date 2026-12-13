"""Extend only the Finance Lead branch in the shared invoice obligation guard."""
from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0124_lines_11_to_18_guards')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(PRIOR.FINANCE_LEAD_ACTIONS) | {
    'finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver',
}))


def forwards(apps, schema_editor):
    def listed(actions):
        return ','.join(f"'{action}'" for action in actions)

    body = (
        PRIOR.PRIOR_ROLES.ROLE % listed(FINANCE_LEAD_ACTIONS)
        + PRIOR.PRIOR_PREPARER.ASSIGNED % listed(PRIOR.PRIOR_PREPARER.ASSIGNED_ACTIONS)
        + PRIOR.ROLE_BRANCH_TEMPLATE.format(actions=listed(PRIOR.PMO_LEAD_ACTIONS), mode='lead', role='pmo-lead')
        + PRIOR.ROLE_BRANCH_TEMPLATE.format(actions=listed(PRIOR.CTO_ACTIONS), mode='standalone', role='cto')
    )
    schema_editor.execute(PRIOR.PRIOR_ROLES.definition('psl_schedules_grants', body), params=None)


def backwards(apps, schema_editor):
    PRIOR._install_extended_schedules_grants(schema_editor)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0136_stop_finance_milestone_handoffs')]
    operations = [migrations.RunPython(forwards, backwards)]
