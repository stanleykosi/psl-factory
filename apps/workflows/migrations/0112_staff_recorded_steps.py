"""Steps recorded for people who cannot sign in (design engineer decision, 3 Dec 2026).

The project's PM records a planning department owner's source decision, and the PMO Lead records the leadership monthly
review, each with proof, as "Recorded by X for Y". The database guards accept such a record only from the recorder's own
authority (the PM's D05 assignment and planning reads; the PMO Lead's current lead staff role) with its recording history,
never as the department owner or the configured reviewer.
"""

from importlib import import_module

from django.db import migrations


PRIOR = import_module('apps.workflows.migrations.0103_leadership_department_scope')
DEPARTMENT = 'psl_progress_department(bigint,bigint,text)'
REVIEW = 'psl_leadership_review(uuid,bigint,bigint)'
OWNER = """ RETURN (o.status='referenced' AND o.snapshot=pins AND o.actor_id=(route->>'owner_id')::bigint
 AND psl_escalation_authority(cid,o.actor_id,expected_role,false,o.snapshot->'source_authority')
 AND psl_schedules_grants(cid,o.actor_id,ARRAY['case.read','approval.read','approval.verify','approval.source.read:'||(route->>'system')])
"""
OWNER_OR_RECORDED = """ RETURN (o.status='referenced' AND o.snapshot=pins AND ((o.actor_id=(route->>'owner_id')::bigint
 AND psl_escalation_authority(cid,o.actor_id,expected_role,false,o.snapshot->'source_authority')
 AND psl_schedules_grants(cid,o.actor_id,ARRAY['case.read','approval.read','approval.verify','approval.source.read:'||(route->>'system')]))
 OR (o.snapshot->'source_authority'->'staff_record'->>'protocol'='staff-recorded-decision/v1'
  AND o.snapshot->'source_authority'->'staff_record'->>'for_role'=expected_role
  AND o.actor_id<>(route->>'owner_id')::bigint
  AND EXISTS(SELECT 1 FROM auth_user owner WHERE owner.id=(route->>'owner_id')::bigint
   AND (NOT owner.is_active OR owner.password LIKE '!%'))
  AND psl_escalation_authority(cid,o.actor_id,'PM',false,o.snapshot->'source_authority'->'staff_record'->'recorder')
  AND psl_schedules_grants(cid,o.actor_id,ARRAY['case.read','approval.read','planning.coordinate','approval.source.read:'||(route->>'system')])
  AND EXISTS(SELECT 1 FROM core_audit a WHERE a.case_id=cid AND a.actor_id=o.actor_id
   AND a.action='planning.department_decision_staff_recorded' AND a.data->>'observation'=o.id::text)))
"""
REVIEWER = " RETURN psl_reporting_grants(cid,rv.actor_id,ARRAY['case.read','document.review_controlled'])"
RECORDED_REVIEW = """ IF rv.authority ? 'staff_record' THEN
  RETURN rv.authority->'staff_record'->>'protocol'='staff-recorded-decision/v1'
   AND rv.authority->'staff_record'->>'for_role'=role_name AND NOT rv.delegated
   AND rv.authority-'staff_record'=jsonb_build_object('OPS.leadership_review_authority',cfg.id)
   AND psl_leadership_lead(cid,rv.actor_id)='pmo-lead'
   AND psl_leadership_access(cid,rv.actor_id,(SELECT manifest FROM pmo_minutesreportbinding WHERE version_id=vid))
   AND EXISTS(SELECT 1 FROM core_audit a WHERE a.case_id=cid AND a.actor_id=rv.actor_id
    AND a.action='leadership.review_staff_recorded' AND a.data->>'review'=rv.id::text)
   AND EXISTS(SELECT 1 FROM workflows_humantask ht WHERE ht.version_id=vid AND ht.required_role=role_name AND ht.status='completed');
 END IF;
""" + REVIEWER


def forwards(apps, schema_editor):
    PRIOR.update(schema_editor, DEPARTMENT, lambda sql: PRIOR.replace_once(sql, OWNER, OWNER_OR_RECORDED))
    PRIOR.update(schema_editor, REVIEW, lambda sql: PRIOR.replace_once(sql, REVIEWER, RECORDED_REVIEW))


def backwards(apps, schema_editor):
    PRIOR.update(schema_editor, REVIEW, lambda sql: PRIOR.replace_once(sql, RECORDED_REVIEW, REVIEWER))
    PRIOR.update(schema_editor, DEPARTMENT, lambda sql: PRIOR.replace_once(sql, OWNER_OR_RECORDED, OWNER))


class Migration(migrations.Migration):
    dependencies = [('workflows', '0111_leadership_private_projects'), ('pmo', '0086_leadership_period_owner')]
    operations = [migrations.RunPython(forwards, backwards)]
