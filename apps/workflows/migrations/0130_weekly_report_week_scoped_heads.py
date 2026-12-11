"""11 Dec 2026 (finding 50): a weekly report is a snapshot of one week.

The publication guard compared every action, issue and change request on the project with the report's snapshot, so later work on the
project (new minutes, an escalation, an issue update) stopped an approved report from being sent. The Python rule (factory_reporting.manifest_current)
already ignores that: meetings and milestones in the week must be as drafted; every action, issue and change request in the snapshot must
still exist at the version drafted or a later one. The guard now says the same. Meetings and milestones keep exact equality.
"""
from django.db import migrations

NEW = r"""
CREATE OR REPLACE FUNCTION psl_reporting_heads(cid uuid,m jsonb,s timestamptz,t timestamptz) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT m->>'source_mode'='weekly_client_facts/v1'
 AND m-ARRAY['source_mode','meetings','actions','milestones','issues','changes','client_content']='{}'::jsonb
 AND m->'meetings'=COALESCE((SELECT jsonb_agg(jsonb_build_array(x.id,x.current_id) ORDER BY x.id) FROM pmo_meeting x JOIN pmo_meetingversion v ON v.id=x.current_id WHERE x.case_id=cid AND v.occurred_at>=s AND v.occurred_at<t),'[]'::jsonb)
 AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(m->'actions') e WHERE NOT EXISTS(SELECT 1 FROM pmo_actionitem x WHERE x.case_id=cid AND x.id=(e->>0)::bigint AND x.current_id>=(e->>1)::bigint))
 AND m->'milestones'=COALESCE((SELECT jsonb_agg(id ORDER BY id) FROM pmo_milestone WHERE case_id=cid AND completed_at>=s AND completed_at<t),'[]'::jsonb)
 AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(m->'issues') e WHERE NOT EXISTS(SELECT 1 FROM pmo_issue x WHERE x.case_id=cid AND x.id=(e->>0)::bigint AND x.current_id>=(e->>1)::bigint))
 AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(m->'changes') e WHERE NOT EXISTS(SELECT 1 FROM pmo_changerequest x WHERE x.case_id=cid AND x.id=(e->>0)::bigint AND x.current_id>=(e->>1)::bigint));
$$;
"""

OLD = r"""
CREATE OR REPLACE FUNCTION psl_reporting_heads(cid uuid,m jsonb,s timestamptz,t timestamptz) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT m->>'source_mode'='weekly_client_facts/v1'
 AND m-ARRAY['source_mode','meetings','actions','milestones','issues','changes','client_content']='{}'::jsonb
 AND m->'meetings'=COALESCE((SELECT jsonb_agg(jsonb_build_array(x.id,x.current_id) ORDER BY x.id) FROM pmo_meeting x JOIN pmo_meetingversion v ON v.id=x.current_id WHERE x.case_id=cid AND v.occurred_at>=s AND v.occurred_at<t),'[]'::jsonb)
 AND m->'actions'=COALESCE((SELECT jsonb_agg(jsonb_build_array(id,current_id) ORDER BY id) FROM pmo_actionitem WHERE case_id=cid),'[]'::jsonb)
 AND m->'milestones'=COALESCE((SELECT jsonb_agg(id ORDER BY id) FROM pmo_milestone WHERE case_id=cid AND completed_at>=s AND completed_at<t),'[]'::jsonb)
 AND m->'issues'=COALESCE((SELECT jsonb_agg(jsonb_build_array(id,current_id) ORDER BY id) FROM pmo_issue WHERE case_id=cid),'[]'::jsonb)
 AND m->'changes'=COALESCE((SELECT jsonb_agg(jsonb_build_array(id,current_id) ORDER BY id) FROM pmo_changerequest WHERE case_id=cid),'[]'::jsonb);
$$;
"""


class Migration(migrations.Migration):
    dependencies = [('workflows', '0129_escalation_verified_by_recorded_send')]
    operations = [migrations.RunSQL(NEW, OLD)]
