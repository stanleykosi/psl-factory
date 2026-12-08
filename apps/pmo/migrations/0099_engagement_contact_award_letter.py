"""8 Dec 2026: a project contact may be proven by the won bid's award letter (`rfp_outcome`).

Python already accepts the award letter as contact proof for a direct-win engagement. The database check that a saved
project detail is still current listed only the engagement source and a policy decision, so registering a direct win
whose contact was proved by the award letter was refused at the last step. Only that proof-kind list changes.
"""
from django.db import migrations

SIGNATURE = 'psl_engagement_details_current(bigint)'
OLD = "e.kind IN ('engagement_source','policy_decision')"
NEW = "e.kind IN ('engagement_source','rfp_outcome','policy_decision')"


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [SIGNATURE])
        ddl = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError('Unrecognized engagement details current check')
    schema_editor.execute(ddl.replace(old, new), params=None)


class Migration(migrations.Migration):
    dependencies = [('pmo', '0098_issue_tracker_template_fields')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
