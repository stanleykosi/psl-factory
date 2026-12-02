"""Finance Lead review assignments to her own team, and staff-assigned schedule and fixed asset reviews (2 Dec 2026).

* A Finance review assignment (schedule, fixed asset schedule, invoice or accounting) may name a current member of the
  assigning person's Finance team whose membership is on another project of the same organisation, while that person is
  still the team's current lead. Every other assignment keeps the same-project membership rule.
* A schedule assignment may also bind a fixed asset (PPE) schedule.
* A schedule or fixed asset review recorded by the exact current assignee through the staff desk satisfies the lines'
  verified-output checks (as stored grants do), with the existing authority and role checks unchanged. That includes the
  fixed asset line's own verified-output check, which listed each reviewer's stored grant.

tests/test_finance_team_reviews.py checks these definitions against the live database (drift).
"""
from importlib import import_module

from django.db import migrations

rewrite = import_module('apps.identity.migrations.0018_reuse_scoped_factory_approvals').rewrite

FINANCE_SUBJECT = "a.factory_kind IN ('invoice','accounting')"

SCOPE = """
CREATE FUNCTION psl_staff_finance_team_scope(cid uuid, mid bigint, aid bigint, finance_subject boolean)
RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT COALESCE(finance_subject,false) AND EXISTS(
  SELECT 1 FROM identity_staffmembership m
   JOIN core_case home ON home.id=m.case_id
   JOIN core_case target ON target.id=cid AND target.kind='project' AND target.tenant=home.tenant
    AND target.synthetic=home.synthetic
   JOIN identity_staffmembership lead ON lead.team_id=m.team_id AND lead.user_id=aid AND lead.active
    AND lead.mode='lead' AND lead.role='finance-lead'
   JOIN auth_user lead_user ON lead_user.id=lead.user_id AND lead_user.is_active
  WHERE m.id=mid AND m.active AND m.role='finance-lead' AND m.user_id<>aid);
$$;
CREATE FUNCTION psl_staff_schedule_review_current(rid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM identity_staffschedulereviewuse receipt
   JOIN finance_schedulereview r ON r.id=receipt.review_id
   JOIN identity_staffassignment a ON a.id=receipt.assignment_id AND a.schedule_id=r.work_id
   JOIN identity_staffmembership m ON m.id=a.membership_id AND m.active AND m.user_id=r.actor_id
   JOIN auth_user reviewer ON reviewer.id=m.user_id AND reviewer.is_active
   JOIN finance_schedulework w ON w.id=r.work_id AND w.case_id=a.case_id
  WHERE r.id=rid AND (m.case_id=a.case_id OR psl_staff_finance_team_scope(a.case_id,m.id,a.actor_id,true)));
$$;
"""

SCHEDULE_GRANTS = "psl_schedules_grants(w.case_id,r.actor_id,ARRAY['case.read','finance.read','schedules.read','schedules.review'])"
PPE_GRANTS = "psl_ppe_grants(w.case_id,r.actor_id,ARRAY['case.read','finance.read','ppe.read','ppe.review'])"

CHECKS = (
    ('psl_staff_assignment_guard()',
     'WHERE id=NEW.membership_id AND case_id=NEW.case_id AND active;',
     'WHERE id=NEW.membership_id AND active AND (case_id=NEW.case_id OR psl_staff_finance_team_scope(NEW.case_id,id,'
     "NEW.actor_id,NEW.schedule_id IS NOT NULL OR NEW.factory_kind IN ('invoice','accounting')));"),
    ('psl_staff_assignment_guard()',
     "w.case_id=NEW.case_id AND w.kind IN ('income','inventory')",
     "w.case_id=NEW.case_id AND w.kind IN ('income','inventory','ppe_schedule')"),
    ('psl_staff_factory_review_guard()',
     'WHERE id=a.membership_id AND active AND case_id=a.case_id;',
     f'WHERE id=a.membership_id AND active AND (case_id=a.case_id OR psl_staff_finance_team_scope(a.case_id,id,a.actor_id,{FINANCE_SUBJECT}));'),
    ('psl_staff_factory_review_current(uuid,bigint,text,bigint,bigint,text,text)',
     'JOIN identity_staffmembership m ON m.id=a.membership_id AND m.case_id=a.case_id',
     'JOIN identity_staffmembership m ON m.id=a.membership_id AND (m.case_id=a.case_id OR '
     f'psl_staff_finance_team_scope(a.case_id,m.id,a.actor_id,{FINANCE_SUBJECT}))'),
    ('psl_schedules_review_current(bigint)', SCHEDULE_GRANTS,
     f'({SCHEDULE_GRANTS} OR psl_staff_schedule_review_current(r.id))'),
    ('psl_ppe_review_current(bigint)', PPE_GRANTS, f'({PPE_GRANTS} OR psl_staff_schedule_review_current(r.id))'),
    # The fixed asset line's verified output also lists each reviewer's stored grant; accept the exact staff receipt too.
    ('psl_factory_identity()', 'FROM (VALUES(sr.actor_id),(rr.actor_id)) reviewer(id)',
     'FROM (VALUES(sr.actor_id,sr.id),(rr.actor_id,rr.id)) reviewer(id,review)'),
    ('psl_factory_identity()', 'WHERE NOT EXISTS(SELECT 1 FROM auth_user u JOIN identity_grant g ON g.user_id=u.id',
     'WHERE NOT psl_staff_schedule_review_current(reviewer.review) AND NOT EXISTS(SELECT 1 FROM auth_user u JOIN '
     'identity_grant g ON g.user_id=u.id'),
)

FORWARD = SCOPE + ''.join(rewrite(signature, before, after) for signature, before, after in CHECKS)
REVERSE = ''.join(rewrite(signature, after, before) for signature, before, after in reversed(CHECKS)) + """
DROP FUNCTION psl_staff_schedule_review_current(bigint);
DROP FUNCTION psl_staff_finance_team_scope(uuid,bigint,bigint,boolean);
"""


class Migration(migrations.Migration):
    dependencies = [
        ('identity', '0021_current_pmo_direct_planning'),
        ('workflows', '0107_finance_lead_invoice_draft'),
    ]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
