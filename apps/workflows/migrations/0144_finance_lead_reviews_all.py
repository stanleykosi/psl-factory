"""The Finance Lead reviews and approves every Finance step, including work she prepared, confirmed or verified herself.

19 Dec 2026 (design engineer, PSL to confirm): PSL has one Finance person, the Finance Lead, who does everything. A Finance
team member PSL adds later is an extra hand; the Finance Lead still reviews and approves.

1. The Finance Lead branch of `psl_schedules_grants` (as 0143 left it) gains `FINANCE_LEAD_REVIEWS`, the review and approval
   actions of the Finance lines, and the Finance Lead branch of `psl_ppe_grants` (as 0117 left it) gains the two its callers
   ask for (`ppe.review`, `finance.review`). Same rule as 0105: a current finance-lead membership in the project's
   organisation. Stored grants and the other roles' branches are unchanged; a Finance team member gains nothing.
2. Where a guard refuses the person who prepared, confirmed or verified the work, the current Finance Lead passes:
   - the ledger check's verification (`psl_factory_ledger_guard`), the business-unit authority (`psl_bu_authority`), the
     forecast review and its supporting evidence (`psl_forecast_review_authorized`, `psl_forecast_support_authorized`) and a
     payment's first check (`psl_cash_first_reported_amount_lot_guard`) when the decision records `self_review` (the
     services add it only when the different-person rule would otherwise refuse her);
   - a ledger resolution (`psl_factory_ledger_resolution_current`) when its configured reviewer is the current Finance Lead.
   - an asset line's completion (`psl_factory_identity`), which also accepted only a stored `ppe.review` grant for the
     schedule and register reviewers: the current Finance Lead now passes through her role.
   Everyone else is still refused by the same clause.
"""
from importlib import import_module

from django.db import migrations

SCHEDULES = import_module('apps.workflows.migrations.0143_finance_lead_ledger_verify')
PPE = import_module('apps.workflows.migrations.0117_phase0_guard_and_pmo_lead_fixes')

# Frozen copy of FINANCE_LEAD_REVIEWS (apps/identity/factory_access.py); tests/test_finance_lead_guards.py compares the two.
REVIEWS = ('bu.review', 'finance.forecast.actual_verify', 'finance.forecast.review', 'finance.review', 'ledger.resolve',
           'ledger.resolve_review', 'ledger.review', 'ppe.review', 'schedules.review')
FINANCE_LEAD_ACTIONS = tuple(sorted(set(SCHEDULES.FINANCE_LEAD_ACTIONS) | set(REVIEWS)))
PPE_FINANCE_LEAD_ACTIONS = tuple(sorted(set(PPE.FINANCE_LEAD_ACTIONS) | {'ppe.review', 'finance.review'}))

HELPERS = """
CREATE OR REPLACE FUNCTION psl_finance_lead_current(cid uuid, uid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT 1 FROM core_case home
  JOIN core_case team ON team.tenant=home.tenant AND team.synthetic=home.synthetic AND team.kind='project'
  JOIN identity_staffmembership m ON m.case_id=team.id
  JOIN auth_user u ON u.id=m.user_id AND u.is_active
  WHERE home.id=cid AND home.kind='project' AND m.user_id=uid AND m.active AND m.mode='lead' AND m.role='finance-lead');
$$;

CREATE OR REPLACE FUNCTION psl_finance_lead_self_review(cid uuid, uid bigint, authority jsonb) RETURNS boolean
LANGUAGE sql STABLE AS $$
 SELECT COALESCE(authority->'self_review'='true'::jsonb, false) AND psl_finance_lead_current(cid, uid);
$$;
"""
DROP = """
DROP FUNCTION IF EXISTS psl_finance_lead_self_review(uuid,bigint,jsonb);
DROP FUNCTION IF EXISTS psl_finance_lead_current(uuid,bigint);
"""


def listed(actions):
    return ','.join(f"'{action}'" for action in actions)


REWRITES = (
    ('psl_schedules_grants(uuid,bigint,text[])', listed(SCHEDULES.FINANCE_LEAD_ACTIONS), listed(FINANCE_LEAD_ACTIONS)),
    ('psl_ppe_grants(uuid,bigint,text[])', listed(PPE.FINANCE_LEAD_ACTIONS), listed(PPE_FINANCE_LEAD_ACTIONS)),
    ('psl_factory_ledger_guard()',
     'AND r.actor_id NOT IN (l.actor_id,x.actor_id)',
     'AND (r.actor_id NOT IN (l.actor_id,x.actor_id) OR psl_finance_lead_self_review(NEW.case_id,r.actor_id,r.authority))'),
    ('psl_factory_ledger_guard()',
     "AND r.authority-ARRAY['F01.review_authority','D05.role_principal_assignments']='{}'::jsonb",
     "AND r.authority-ARRAY['F01.review_authority','D05.role_principal_assignments','self_review']='{}'::jsonb"),
    ('psl_factory_ledger_resolution_current(bigint)',
     'OR count_members<2 OR rr.actor_id=r.actor_id',
     'OR count_members<2 OR (rr.actor_id=r.actor_id AND NOT psl_finance_lead_current(r.case_id,rr.actor_id))'),
    ('psl_factory_ledger_resolution_current(bigint)',
     'IF rr.actor_id IN (m.actor_id,x.actor_id) OR',
     'IF (rr.actor_id IN (m.actor_id,x.actor_id) AND NOT psl_finance_lead_current(m.case_id,rr.actor_id)) OR'),
    ('psl_bu_authority(bigint,bigint,text,jsonb)',
     "OR w.actor_id<>uid));",
     "OR w.actor_id<>uid OR psl_finance_lead_self_review(w.case_id,uid,pins)));"),
    ('psl_forecast_review_authorized(finance_forecastrun,finance_forecastreview)',
     "AND (r.actor_id<>rv.actor_id OR rule->'allow_preparer_review'='true'::jsonb))",
     "AND (r.actor_id<>rv.actor_id OR rule->'allow_preparer_review'='true'::jsonb"
     " OR psl_finance_lead_self_review(r.case_id,rv.actor_id,rv.authority)))"),
    ('psl_forecast_support_authorized(finance_forecastitemsupport)',
     "AND (s.actor_id<>v.actor_id OR rule->'allow_preparer_review'='true'::jsonb));",
     "AND (s.actor_id<>v.actor_id OR rule->'allow_preparer_review'='true'::jsonb"
     " OR psl_finance_lead_self_review(v.case_id,v.actor_id,v.authority)));"),
    ('psl_factory_identity()',
     "g.case_id=NEW.case_id AND g.action='ppe.review' AND g.active)))",
     "g.case_id=NEW.case_id AND g.action='ppe.review' AND g.active)"
     " AND NOT psl_finance_lead_current(NEW.case_id,reviewer.id)))"),
    ('psl_cash_first_reported_amount_lot_guard()',
     "OR (NEW.actor_id=base.actor_id AND COALESCE(recorder->>'allow_reporter_verify','false')<>'true')",
     "OR (NEW.actor_id=base.actor_id AND COALESCE(recorder->>'allow_reporter_verify','false')<>'true'"
     " AND NOT psl_finance_lead_self_review(base.case_id,NEW.actor_id,NEW.authority))"),
)


def replace(schema_editor, signature, old, new):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
        definition = cursor.fetchone()[0]
    if definition.count(old) != 1:
        raise RuntimeError(f'Unexpected Finance Lead review clause in {signature}')
    schema_editor.execute(definition.replace(old, new), params=None)


def forwards(apps, schema_editor):
    schema_editor.execute(HELPERS, params=None)
    for signature, old, new in REWRITES:
        replace(schema_editor, signature, old, new)


def backwards(apps, schema_editor):
    for signature, old, new in reversed(REWRITES):
        replace(schema_editor, signature, new, old)
    schema_editor.execute(DROP, params=None)


class Migration(migrations.Migration):
    dependencies = [('workflows', '0143_finance_lead_ledger_verify')]
    operations = [migrations.RunPython(forwards, backwards)]
