"""8 Dec 2026: the engagement verification guard accepts the PMO Lead's role for the PM assignment.

The PMO Lead holds `engagement.assign` through the role (LEAD_ACTIONS), not as a stored grant on each project, and Python
accepts that. The database guard only counted stored grants, so a work whose PM was confirmed by the PMO Lead could never
reach its verified state. The guard now also accepts a current PMO Lead (active staff membership, lead mode) for exactly
this one action; every other check of the guard is unchanged.
"""
from django.db import migrations

OLD = "AND psl_schedules_grants(w.case_id,a.actor_id,ARRAY['engagement.assign'])"
NEW = ("AND (psl_schedules_grants(w.case_id,a.actor_id,ARRAY['engagement.assign']) "
       "OR psl_engagement_pmo_lead(w.case_id,a.actor_id))")

HELPER = """
CREATE OR REPLACE FUNCTION psl_engagement_pmo_lead(cid uuid, uid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM auth_user WHERE id=uid AND is_active)
  AND EXISTS(SELECT 1 FROM core_case home
   JOIN core_case assigned ON assigned.tenant=home.tenant AND assigned.synthetic=home.synthetic AND assigned.kind='project'
   JOIN identity_staffmembership membership ON membership.case_id=assigned.id
   WHERE home.id=cid AND home.kind='project' AND membership.user_id=uid AND membership.active
    AND membership.mode='lead' AND membership.role='pmo-lead')
$$;
"""


def swap(schema_editor, forward):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('psl_engagement_factory_current(workflows_factorywork,jsonb)'::regprocedure)")
        ddl = cursor.fetchone()[0]
    old, new = (OLD, NEW) if forward else (NEW, OLD)
    if ddl.count(old) != 1:
        raise RuntimeError('psl_engagement_factory_current has an unexpected assignment-grant clause')
    if forward:
        schema_editor.execute(HELPER)
    schema_editor.execute(ddl.replace(old, new), params=None)
    if not forward:
        schema_editor.execute('DROP FUNCTION psl_engagement_pmo_lead(uuid, bigint)')


class Migration(migrations.Migration):
    dependencies = [('workflows', '0120_commercial_verified_by_recorded_send'), ('pmo', '0098_issue_tracker_template_fields'),
                    ('identity', '0023_phase2_identity_indexes')]
    operations = [migrations.RunPython(lambda apps, editor: swap(editor, True), lambda apps, editor: swap(editor, False))]
