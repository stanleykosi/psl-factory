"""9 Dec 2026 (live QA): align CEO's leadership report DB read guard with CEO_ACTIONS.

psl_leadership_access_selected checks meeting.read, issue.read and change.read via
psl_leadership_role_grants. CEO_ACTIONS already grants those read actions in Python;
add them to the CEO branch of psl_leadership_role_grants so CEO can open Leadership
reports covering meetings, issues and changes without 403.
"""
from django.db import migrations


SQL_FORWARD = r"""
CREATE OR REPLACE FUNCTION psl_leadership_role_grants(cid uuid, uid bigint, actions text[]) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT psl_reporting_grants(cid, uid, actions)
  OR COALESCE((
   SELECT actions <@ ARRAY['case.read','report.read','factory.start','evidence.add','document.receive:internal','document.receive:management']::text[]
       OR (lead_role='pmo-lead' AND actions <@ ARRAY[
           'case.read','report.read','report.draft','factory.start','factory.execute','factory.manage',
           'evidence.add','meeting.read','issue.read','change.read',
           'document.read','document.draft','document.request_review','document.publish','document.review_controlled',
           'document.receive:internal','document.receive:management'
       ]::text[])
   FROM psl_leadership_lead(cid, uid) lead_role WHERE lead_role IS NOT NULL), false)
  OR (psl_leadership_ceo(cid, uid) AND actions <@ ARRAY[
      'case.read','report.read','document.read','meeting.read','issue.read','change.read',
      'document.receive:internal','document.receive:management'
  ]::text[]);
$$;
"""

SQL_BACKWARD = r"""
CREATE OR REPLACE FUNCTION psl_leadership_role_grants(cid uuid, uid bigint, actions text[]) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT psl_reporting_grants(cid, uid, actions)
  OR COALESCE((
   SELECT actions <@ ARRAY['case.read','report.read','factory.start','evidence.add','document.receive:internal','document.receive:management']::text[]
       OR (lead_role='pmo-lead' AND actions <@ ARRAY[
           'case.read','report.read','report.draft','factory.start','factory.execute','factory.manage',
           'evidence.add','meeting.read','issue.read','change.read',
           'document.read','document.draft','document.request_review','document.publish','document.review_controlled',
           'document.receive:internal','document.receive:management'
       ]::text[])
   FROM psl_leadership_lead(cid, uid) lead_role WHERE lead_role IS NOT NULL), false)
  OR (psl_leadership_ceo(cid, uid) AND actions <@ ARRAY[
      'case.read','report.read','document.read','document.receive:internal','document.receive:management'
  ]::text[]);
$$;
"""


class Migration(migrations.Migration):
    dependencies = [('workflows', '0125_weekly_verified_by_recorded_send')]
    operations = [migrations.RunSQL(SQL_FORWARD, reverse_sql=SQL_BACKWARD)]
