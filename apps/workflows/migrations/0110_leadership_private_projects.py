"""Leadership reports never cover payroll or BU totals projects (design engineer decision, 3 Dec 2026).

A report over all PSL projects, or over the projects a preparer may read, leaves out every project holding a payroll
access rule (F16) or a BU event-source rule (F44), in any state. Their private pay and BU data never reach a leadership
report, so its preparer and inbox need no read on them. The publication guard rebuilds the same coverage, so it agrees.
"""

from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0103_leadership_department_scope')
SIGNATURE = 'psl_leadership_project_scope(uuid,jsonb)'
PRIVATE = ("AND NOT EXISTS(SELECT 1 FROM policy_configuration private WHERE private.case_id=project.id"
           " AND private.component IN ('F16.input_access_rules','F44.source_rules'))")
CHANGES = (
    ("WHERE home.id=cid AND home.kind='project' ORDER BY project.id) INTO project_ids;",
     f"WHERE home.id=cid AND home.kind='project' {PRIVATE} ORDER BY project.id) INTO project_ids;"),
    ("WHERE home.id=cid AND home.kind='project'\n              ORDER BY project.id LIMIT 17) INTO project_ids;",
     f"WHERE home.id=cid AND home.kind='project' {PRIVATE}\n              ORDER BY project.id LIMIT 17) INTO project_ids;"),
)


def edit(sql, changes):
    for before, after in changes:
        sql = PRIOR.replace_once(sql, before, after)
    return sql


def forwards(apps, schema_editor):
    PRIOR.update(schema_editor, SIGNATURE, lambda sql: edit(sql, CHANGES))


def backwards(apps, schema_editor):
    PRIOR.update(schema_editor, SIGNATURE, lambda sql: edit(sql, ((after, before) for before, after in CHANGES)))


class Migration(migrations.Migration):
    dependencies = [('workflows', '0109_leadership_current_summary'), ('policy', '0001_initial')]
    operations = [migrations.RunPython(forwards, backwards)]
