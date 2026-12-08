"""8 Dec 2026 (D-236): an assignment recorded automatically from the project's one current PM appointment is accepted.

When a project has exactly one current PM in Who does what, the factory records that person as the engagement's PM from the
appointment alone (`data.automatic`), with no second confirmation and no assignment rule. Two database checks assumed a
person had confirmed the PM under a rule: the history guard asked for a configuration, and the verification guard asked for
the assigner's grant, the rule and the assigner's role. For an automatic record only, they ask instead that the record's
authority is the PM's own current appointment and that the PM may still read the engagement. The PM's own appointment,
read access, the capture, the registration and every other clause are checked exactly as before.
"""
from django.db import migrations

AUTO = "a.data->>'automatic'='true'"

HISTORY_OLD = "IF NEW.kind IN ('assignment','registration') AND NOT EXISTS("
HISTORY_NEW = ("IF NEW.kind IN ('assignment','registration') AND (NEW.kind='registration' OR "
               "NEW.data->>'automatic' IS DISTINCT FROM 'true') AND NOT EXISTS(")

CURRENT = [
    ("AND (psl_schedules_grants(w.case_id,a.actor_id,ARRAY['engagement.assign']) OR psl_engagement_pmo_lead(w.case_id,a.actor_id))",
     f"AND (({AUTO} AND a.data->'authority'=a.data->'pm_authority' AND psl_schedules_grants(w.case_id,a.actor_id,ARRAY['case.read','engagement.read'])) "
     "OR psl_schedules_grants(w.case_id,a.actor_id,ARRAY['engagement.assign']) OR psl_engagement_pmo_lead(w.case_id,a.actor_id))"),
    ("AND psl_schedules_policy_current(w.case_id,(a.data->>'policy')::bigint)",
     f"AND ({AUTO} OR psl_schedules_policy_current(w.case_id,(a.data->>'policy')::bigint))"),
    ("AND psl_schedules_role_current(w.case_id,a.actor_id,a.data->'authority',a.data->>'role')",
     f"AND ({AUTO} OR psl_schedules_role_current(w.case_id,a.actor_id,a.data->'authority',a.data->>'role'))"),
    ("AND EXISTS(SELECT 1 FROM jsonb_array_elements(psl_schedules_values((a.data->>'policy')::bigint)) v WHERE v->'assignment_roles' ? (a.data->>'role'))",
     f"AND ({AUTO} OR EXISTS(SELECT 1 FROM jsonb_array_elements(psl_schedules_values((a.data->>'policy')::bigint)) v WHERE v->'assignment_roles' ? (a.data->>'role')))"),
]


def definition(cursor, signature):
    cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
    return cursor.fetchone()[0]


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        history = definition(cursor, 'psl_engagement_history_guard()')
        current = definition(cursor, 'psl_engagement_factory_current(workflows_factorywork,jsonb)')
    old, new = (HISTORY_OLD, HISTORY_NEW) if forward else (HISTORY_NEW, HISTORY_OLD)
    if history.count(old) != 1:
        raise RuntimeError('Unrecognized engagement history guard')
    schema_editor.execute(history.replace(old, new), params=None)
    for old, new in CURRENT:
        old, new = (old, new) if forward else (new, old)
        if current.count(old) != 1:
            raise RuntimeError('Unrecognized engagement verification guard clause')
        current = current.replace(old, new)
    schema_editor.execute(current, params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0121_engagement_guard_pmo_lead_assigner'), ('pmo', '0099_engagement_contact_award_letter')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
