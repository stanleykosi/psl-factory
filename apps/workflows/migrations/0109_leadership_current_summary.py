"""A leadership report from current information can be published: the guard reads its basis from the intake.

0104 taught the document guard the "As of" summary of a current-information report, but read the basis from `packet`
after `packet` had been reassigned to the narrative body, so the guard always expected the dated summary and refused
every current-information publication. The basis now comes from the intake evidence `e` itself.
"""

from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0103_leadership_department_scope')
SIGNATURE = 'psl_leadership_document(bigint,bigint,bigint)'
BEFORE = "CASE WHEN packet->'inputs'->'scope'->>'basis'='current_information'"
AFTER = "CASE WHEN psl_escalation_json(e.body)->'inputs'->'scope'->>'basis'='current_information'"


def forwards(apps, schema_editor):
    PRIOR.update(schema_editor, SIGNATURE, lambda sql: PRIOR.replace_once(sql, BEFORE, AFTER))


def backwards(apps, schema_editor):
    PRIOR.update(schema_editor, SIGNATURE, lambda sql: PRIOR.replace_once(sql, AFTER, BEFORE))


class Migration(migrations.Migration):
    dependencies = [('workflows', '0108_finance_team_review_assignments')]
    operations = [migrations.RunPython(forwards, backwards)]
