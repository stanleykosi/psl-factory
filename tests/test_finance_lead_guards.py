"""1 Dec 2026: the Finance Lead runs the asset (PPE) and income-schedule lines through the role, in the database guards too.

19 Dec 2026: PSL has one Finance person. The Finance Lead also reviews and approves the Finance steps through her role,
her own work included (migration 0144); a Finance team member does not.
"""
import copy
import re
from datetime import timedelta
from importlib import import_module
from pathlib import Path

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import TestCase
from django.utils import timezone

from apps.identity.factory_access import FINANCE_LEAD_REVIEWS, LEAD_ACTIONS
from apps.identity.models import Grant
from apps.policy.operator_drafts import draft_operator_policy
from apps.policy.services import transition
from apps.workflows import factory, factory_ppe, factory_schedules
from apps.workflows.models import FactoryWork
from . import ppe_helpers, schedule_helpers
from .helpers import admit_department, rev

MIGRATION = import_module('apps.workflows.migrations.0105_finance_lead_role_guards')
LATEST = import_module('apps.workflows.migrations.0144_finance_lead_reviews_all')
FORECAST = import_module('apps.workflows.migrations.0147_finance_lead_forecast')
MONTH_FINISH = import_module('apps.workflows.migrations.0145_ledger_month_reading_finish')
INVOICE = import_module('apps.workflows.migrations.0107_finance_lead_invoice_draft')
# Reinstalls the whole schedules guard as 0137 left it (invoice authority), whatever later migrations added.
RESTORE = import_module('apps.workflows.migrations.0137_finance_lead_invoice_authority')
APPS = Path(__file__).resolve().parent.parent / 'apps'
CALL = re.compile(r'psl_(?:ppe|schedules)_grants\([^;]*?ARRAY\[([^\]]*)\]')
PREPARATION = ['case.read', 'finance.read', 'ppe.read', 'ppe.capture', 'ppe.prepare', 'ppe.report', 'evidence.add',
               'factory.start', 'factory.execute', 'finance.calculate', 'schedules.read', 'schedules.prepare']
REFUSED = ['policy.configure', 'policy.activate', 'document.publish',
           'document.review_controlled', 'meeting.record', 'validation.accept', 'bu.publish', 'factory.manage',
           'finance.billing.capture', 'finance.publish']
INVOICE_ACTIONS = ('finance.invoice.review', 'finance.invoice.issue', 'finance.invoice.deliver',
                   'finance.cash.record', 'finance.cash.verify', 'finance.cash.assign', 'finance.cash.allocate')


def called_actions():
    """Every action name any migration or guard module passes to the two guard functions."""
    found = set()
    for path in [*APPS.glob('*/migrations/*.py'), *APPS.glob('workflows/*_guard.py')]:
        for array in CALL.findall(path.read_text(encoding='utf-8')):
            found.update(re.findall(r"'([a-z_]+(?:\.[a-z_]+)+)'", array))
    return found


def guard(name, case, user, actions):
    with connection.cursor() as cursor:
        cursor.execute(f'SELECT {name}(%s, %s, %s::text[])', [str(case.pk), user.pk, list(actions)])
        return cursor.fetchone()[0]


class FinanceLeadGuardListTests(TestCase):
    def test_the_migration_list_is_the_finance_lead_actions_the_guards_are_called_with(self):
        self.assertTrue((LEAD_ACTIONS['finance-lead'] & called_actions()).issubset(set(FORECAST.FINANCE_LEAD_ACTIONS)))

    def test_the_migration_reviews_are_the_finance_lead_reviews(self):
        self.assertEqual(set(LATEST.REVIEWS), set(FINANCE_LEAD_REVIEWS))
        self.assertTrue(set(FINANCE_LEAD_REVIEWS) <= LEAD_ACTIONS['finance-lead'])
        self.assertTrue(set(FINANCE_LEAD_REVIEWS) <= set(LATEST.FINANCE_LEAD_ACTIONS))
        self.assertTrue({'ppe.review', 'finance.review'} <= set(LATEST.PPE_FINANCE_LEAD_ACTIONS))

    def test_the_list_holds_only_the_finance_reviews_and_current_policy_reads(self):
        for action in FORECAST.FINANCE_LEAD_ACTIONS:
            if action == 'policy.read' or action in INVOICE_ACTIONS or action in FINANCE_LEAD_REVIEWS:
                continue
            self.assertNotRegex(action, r'review|policy|publish|approve|decide|accept|record|manage', action)
        self.assertFalse({'policy.configure', 'policy.activate'} & set(LATEST.FINANCE_LEAD_ACTIONS))
        self.assertFalse(set(REFUSED) & LEAD_ACTIONS['finance-lead'])


class FinanceLeadGuardTests(TestCase):
    def setUp(self):
        self.f = f = ppe_helpers.fixture()
        self.lead, self.member = admit_department(f['actor'], f['case'], 'finance-lead', member=True)
        for user in (self.lead, self.member):
            Grant.objects.filter(user=user, case=f['case']).delete()

    def test_the_lead_passes_preparation_actions_in_both_guards_without_a_stored_grant(self):
        for name in ('psl_ppe_grants', 'psl_schedules_grants'):
            self.assertTrue(guard(name, self.f['case'], self.lead, PREPARATION), name)
            self.assertTrue(guard(name, self.f['case'], self.lead, ['ppe.prepare']), name)

    def test_the_lead_captures_verifies_and_reviews_a_ledger_source(self):
        """19 Dec 2026: the Finance Lead confirms ledger checks (0143) and reviews them (0144); a member does neither."""
        capture = ['case.read', 'finance.read', 'ledger.read', 'ledger.capture']
        self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, capture))
        self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, capture + ['ledger.verify']))
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, capture))
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, ['ledger.verify']))
        self.assertFalse(guard('psl_ppe_grants', self.f['case'], self.lead, ['ledger.verify']))
        for action in ('ledger.review', 'ledger.resolve', 'ledger.resolve_review'):
            self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, capture + [action]), action)
            self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, [action]), action)
        self.assertIn('ledger.review', LEAD_ACTIONS['finance-lead'])

    def test_the_lead_passes_every_finance_review_in_the_guards_and_a_member_does_not(self):
        case = self.f['case']
        for action in FINANCE_LEAD_REVIEWS:
            self.assertTrue(guard('psl_schedules_grants', case, self.lead, ['case.read', 'finance.read', action]), action)
            self.assertFalse(guard('psl_schedules_grants', case, self.member, [action]), action)
        for action in ('ppe.review', 'finance.review'):
            self.assertTrue(guard('psl_ppe_grants', case, self.lead, ['case.read', 'finance.read', 'ppe.read', action]), action)
            self.assertFalse(guard('psl_ppe_grants', case, self.member, [action]), action)
        self.assertFalse(guard('psl_ppe_grants', case, self.lead, ['ledger.review']))

    def test_the_self_review_helpers_know_only_the_current_lead(self):
        case = self.f['case']

        def ask(sql, *args):
            with connection.cursor() as cursor:
                cursor.execute(sql, [str(case.pk), *args])
                return cursor.fetchone()[0]
        self.assertTrue(ask('SELECT psl_finance_lead_current(%s, %s)', self.lead.pk))
        self.assertFalse(ask('SELECT psl_finance_lead_current(%s, %s)', self.member.pk))
        self.assertFalse(ask('SELECT psl_finance_lead_current(%s, %s)', self.f['actor'].pk))
        self.assertTrue(ask('SELECT psl_finance_lead_self_review(%s, %s, %s::jsonb)', self.lead.pk, '{"self_review": true}'))
        self.assertFalse(ask('SELECT psl_finance_lead_self_review(%s, %s, %s::jsonb)', self.lead.pk, '{}'))
        self.assertFalse(ask('SELECT psl_finance_lead_self_review(%s, %s, %s::jsonb)', self.member.pk, '{"self_review": true}'))
        from apps.identity.team_models import StaffMembership
        StaffMembership.objects.filter(user=self.lead).update(active=False)
        self.assertFalse(ask('SELECT psl_finance_lead_current(%s, %s)', self.lead.pk))

    def test_the_review_migration_goes_back_and_forward(self):
        case = self.f['case']
        with connection.schema_editor(atomic=False) as editor:
            FORECAST.backwards(None, editor)
        self.assertFalse(guard('psl_schedules_grants', case, self.lead, ['finance.forecast.capture']))
        with connection.schema_editor(atomic=False) as editor:
            MONTH_FINISH.backwards(None, editor)
        self.assertFalse(guard('psl_schedules_grants', case, self.lead, ['ledger.private.read']))
        with connection.schema_editor(atomic=False) as editor:
            LATEST.backwards(None, editor)
        self.assertFalse(guard('psl_schedules_grants', case, self.lead, ['ledger.review']))
        self.assertFalse(guard('psl_ppe_grants', case, self.lead, ['ppe.review']))
        self.assertTrue(guard('psl_schedules_grants', case, self.lead, ['ledger.verify']))
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regprocedure('psl_finance_lead_current(uuid,bigint)')")
            self.assertIsNone(cursor.fetchone()[0])
        with connection.schema_editor(atomic=False) as editor:
            LATEST.forwards(None, editor)
        self.assertTrue(guard('psl_schedules_grants', case, self.lead, ['ledger.review']))
        self.assertTrue(guard('psl_ppe_grants', case, self.lead, ['ppe.review']))
        self.assertFalse(guard('psl_schedules_grants', case, self.lead, ['ledger.private.read']))
        with connection.schema_editor(atomic=False) as editor:
            MONTH_FINISH.forwards(None, editor)
        # 0145: the Finance Lead's role reads the private ledger source in the database too, as in the application.
        self.assertTrue(guard('psl_schedules_grants', case, self.lead, ['ledger.private.read']))
        self.assertFalse(guard('psl_schedules_grants', case, self.member, ['ledger.private.read']))
        with connection.schema_editor(atomic=False) as editor:
            FORECAST.forwards(None, editor)
        for action in ['finance.forecast.capture', 'finance.forecast.calculate']:
            self.assertTrue(guard('psl_schedules_grants', case, self.lead, [action]), action)
            self.assertFalse(guard('psl_schedules_grants', case, self.member, [action]), action)

    def test_invoice_authority_is_specific_to_the_active_lead_and_the_schedules_guard(self):
        draft = ['case.read', 'finance.read', 'finance.invoice.draft']
        self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, draft))
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, draft))
        for action in INVOICE_ACTIONS:
            self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, draft + [action]), action)
            self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, [action]), action)
            self.assertFalse(guard('psl_ppe_grants', self.f['case'], self.lead, [action]), action)

    def test_the_lead_holds_the_accounts_agent_invoice_and_review_permissions_only(self):
        from apps.identity.services import require
        case = self.f['case']
        for action in ('agent.finance', 'finance.invoice.draft', *INVOICE_ACTIONS):
            require(self.lead, case, action)
            with self.assertRaises(PermissionDenied):
                require(self.member, case, action)
        for action in FINANCE_LEAD_REVIEWS:
            require(self.lead, case, action)
            with self.assertRaises(PermissionDenied):
                require(self.member, case, action)
        for action in ('finance.publish', 'finance.billing.capture', 'finance.cash.reverse',
                       'finance.cash.successor.request', 'finance.invoice.correct'):
            with self.assertRaises(PermissionDenied):
                require(self.lead, case, action)

    def test_the_lead_is_refused_policy_and_publishing_actions(self):
        for name in ('psl_ppe_grants', 'psl_schedules_grants'):
            for action in REFUSED:
                self.assertFalse(guard(name, self.f['case'], self.lead, [action]), (name, action))
                self.assertFalse(guard(name, self.f['case'], self.lead, ['ppe.prepare', action]), (name, action))

    def test_a_finance_member_without_grants_is_refused(self):
        self.assertFalse(guard('psl_ppe_grants', self.f['case'], self.member, ['ppe.prepare']))
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.member, ['case.read']))

    def test_a_lead_of_another_organisation_is_refused(self):
        from apps.core.models import Case
        other = Case.objects.create(tenant='other-tenant', title='Another organisation', kind='project', synthetic=True)
        self.assertFalse(guard('psl_ppe_grants', other, self.lead, ['ppe.prepare']))
        self.assertFalse(guard('psl_schedules_grants', other, self.lead, ['schedules.prepare']))
        self.assertTrue(guard('psl_ppe_grants', self.f['case'], self.lead, ['ppe.prepare']))

    def test_a_synthetic_lead_is_refused_on_a_real_project(self):
        from apps.core.models import Case
        case = Case.objects.create(tenant=self.f['case'].tenant, title='Real project', kind='project', synthetic=False)
        self.assertFalse(guard('psl_ppe_grants', case, self.lead, ['ppe.prepare']))
        self.assertFalse(guard('psl_schedules_grants', case, self.lead, ['schedules.prepare']))

    def test_a_revoked_membership_is_refused(self):
        from apps.identity.team_models import StaffMembership
        self.assertTrue(guard('psl_ppe_grants', self.f['case'], self.lead, ['ppe.prepare']))
        StaffMembership.objects.filter(user=self.lead).update(active=False)
        self.assertFalse(guard('psl_ppe_grants', self.f['case'], self.lead, ['ppe.prepare']))
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.lead, ['case.read']))

    def test_an_inactive_user_is_refused(self):
        self.lead.is_active = False
        self.lead.save(update_fields=['is_active'])
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.lead, ['schedules.prepare']))

    def test_stored_grants_still_pass_and_the_old_functions_refuse_the_lead(self):
        actor = self.f['actor']
        self.assertTrue(guard('psl_ppe_grants', self.f['case'], actor, ['ppe.review', 'ppe.prepare']))
        with connection.schema_editor(atomic=False) as editor:
            INVOICE.backwards(None, editor)
        self.assertFalse(guard('psl_schedules_grants', self.f['case'], self.lead, ['finance.invoice.draft']))
        self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, ['ledger.capture']))
        with connection.schema_editor(atomic=False) as editor:
            RESTORE.forwards(None, editor)
        self.assertTrue(guard('psl_schedules_grants', self.f['case'], self.lead, ['finance.invoice.draft']))
        with connection.schema_editor(atomic=False) as editor:
            MIGRATION.backwards(None, editor)
        self.assertFalse(guard('psl_ppe_grants', self.f['case'], self.lead, ['ppe.prepare']))
        self.assertTrue(guard('psl_ppe_grants', self.f['case'], actor, ['ppe.review', 'ppe.prepare']))
        with connection.schema_editor(atomic=False) as editor:
            MIGRATION.forwards(None, editor)
        self.assertTrue(guard('psl_ppe_grants', self.f['case'], self.lead, ['ppe.prepare']))


class FinanceLeadRunTests(TestCase):
    def policy(self, f, key, value):
        p = draft_operator_policy(f['actor'], f['case'].pk, key, value, f['e']['policy_decision'].pk,
                                  timezone.now() - timedelta(seconds=1))
        transition(f['actor'], p.pk, 'validated')
        transition(f['actor'], p.pk, 'active')

    def value(self, definition, kind):
        return {'definition': definition, 'max_steps': 40, 'max_tokens': 50000, 'tokens_per_call': 100, 'max_children': 100,
                'max_depth': 3, 'lease_seconds': 30, 'max_age_seconds': 86400, 'required_evidence_kinds': [kind],
                'information_resolver_id': None, 'executor_id': None, 'review_role': None,
                'provider': 'synthetic_factory_v1', 'enabled': True}

    def lead_of(self, f):
        lead, _ = admit_department(f['actor'], f['case'], 'finance-lead')
        Grant.objects.filter(user=lead, case=f['case']).delete()
        return lead

    def nominate(self, f, user, purposes, policy_key, module, d05=True):
        """Name the user as a Finance reviewer, as PSL would: in Who does what (D05) and in the line's reviewer assignments."""
        from apps.policy.services import active_component, register_reference
        from .helpers import activate
        actor, case, proof = f['actor'], f['case'], f['e']['policy_decision']
        if d05:
            ref = register_reference(actor, case.pk, f'finance-lead-review:{user.pk}', 'schema:psl/role-assignment/v1',
                                     {'role': 'Finance', 'user_id': user.pk}, proof.pk)
            previous = active_component('D05.role_principal_assignments', case)
            activate(actor, case, 'D05.role_principal_assignments', [*previous.envelope['value'], ref.ref], proof)
        authority = copy.deepcopy(f['ppe']['authority'] if module is ppe_helpers else f['values']['authority'])
        authority['assignments'] = [*authority['assignments'], {'user_id': user.pk, 'role': 'Finance', 'purposes': purposes}]
        module.policy(f, policy_key, authority)

    def outsider(self, f):
        from apps.identity import staff, teams
        team = teams.create_team(f['actor'], f['case'].pk, 'pmo-lead', 'Lead review pmo')
        _, token = staff.invite_person(f['actor'], f['case'].pk, 'lead-review-pmo', 'lead-review-pmo', 'lead-review-pmo@example.invalid',
                                      rev(f['case']), role='pmo-lead', mode='lead', team_id=team.pk)
        user = staff.accept(token, 'synthetic-department-password')
        Grant.objects.filter(user=user, case=f['case']).delete()
        return user

    def test_a_finance_lead_with_no_grants_runs_the_asset_line_and_reviews_her_own_schedule(self):
        from apps.policy.ppe_validators import AUTH
        f = ppe_helpers.fixture()
        base = self.value(factory_ppe.DEFINITION, 'ppe_register')
        self.policy(f, 'OPS.factory_ppe_execution', base)
        lead, member = admit_department(f['actor'], f['case'], 'finance-lead', member=True)
        Grant.objects.filter(user__in=(lead, member), case=f['case']).delete()
        self.assertFalse(Grant.objects.filter(user=lead).exists())
        self.nominate(f, lead, ['schedule'], AUTH, ppe_helpers)
        ppe_helpers.refresh_after_nomination(f)
        work = factory_ppe.start(lead, f['case'].pk, 'PPE-LEAD', f['register'].pk, None, f['parent'].pk, 'factory-assets',
                                 rev(f['case']))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        schedule = factory_ppe.schedule(work)
        self.assertIsNotNone(schedule, work.finding)
        self.assertEqual(schedule.actor_id, lead.pk)
        self.assertEqual(schedule.result['status'], 'ready')
        self.assertNotEqual(work.status, 'verified')
        # A Finance team member and someone outside Finance cannot review it.
        for other in (member, self.outsider(f)):
            with self.assertRaises(PermissionDenied):
                ppe_helpers.ppe.review(other, f['case'].pk, schedule.pk, 'schedule', 'approve',
                                       f['e']['finance_review'].pk, 'Not a Finance Lead review', rev(f['case']))
        # 19 Dec 2026: the Finance Lead reviews the schedule she prepared; the review records it as her self-review.
        review = ppe_helpers.ppe.review(lead, f['case'].pk, schedule.pk, 'schedule', 'approve',
                                        f['e']['finance_review'].pk, 'Finance Lead reviews her own schedule', rev(f['case']))
        self.assertEqual(review.actor_id, lead.pk)
        self.assertTrue(review.authority['self_review'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_ppe_review_current(%s)', [review.pk])
            self.assertTrue(cursor.fetchone()[0])

    def test_a_named_preparer_who_is_not_the_finance_lead_cannot_review_their_own_schedule(self):
        from apps.policy.ppe_validators import AUTH
        f = ppe_helpers.fixture()
        # The fixture's preparer is already Finance in Who does what; PSL names them as a schedule reviewer too.
        self.nominate(f, f['actor'], ['schedule'], AUTH, ppe_helpers, d05=False)
        ppe_helpers.refresh_after_nomination(f)
        schedule = ppe_helpers.prepare(f, reference='ppe-own')
        self.assertEqual(schedule.actor_id, f['actor'].pk)
        with self.assertRaisesMessage(PermissionDenied, 'Independent Finance reviewer required'):
            ppe_helpers.ppe.review(f['actor'], f['case'].pk, schedule.pk, 'schedule', 'approve',
                                   f['e']['finance_review'].pk, 'Preparer must not review', rev(f['case']))

    def test_a_finance_lead_with_no_grants_runs_the_schedule_line_to_the_review_stop(self):
        f = schedule_helpers.fixture()
        self.policy(f, 'OPS.factory_schedules_execution', self.value(factory_schedules.DEFINITION, factory_schedules.KIND))
        lead = self.lead_of(f)
        payload = copy.deepcopy(f['values']['detail'])
        payload['rows'] = [schedule_helpers.row(f, 'a', '-600'), schedule_helpers.row(f, 'b', '-400')]
        work = factory_schedules.start(lead, f['case'].pk, 'SCHED-LEAD', 'income', f['parent'].pk,
                                       f['e']['income_detail'].pk, payload, 'factory-schedules', rev(f['case']))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        schedule = factory_schedules.schedule(work)
        self.assertIsNotNone(schedule, work.finding)
        self.assertEqual(schedule.actor_id, lead.pk)
        self.assertEqual(schedule.result['adjusted_total'], '-1000')
        self.assertNotEqual(work.status, 'verified')
        schedule_helpers.review(f, schedule)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        self.assertTrue(FactoryWork.objects.filter(pk=work.pk, actor=lead).exists())

    def test_a_finance_lead_with_no_grants_reviews_her_own_income_schedule(self):
        from apps.finance import analysis, schedules
        from apps.policy.schedule_validators import AUTH
        f = schedule_helpers.fixture()
        self.policy(f, 'OPS.factory_schedules_execution', self.value(factory_schedules.DEFINITION, factory_schedules.KIND))
        lead, member = admit_department(f['actor'], f['case'], 'finance-lead', member=True)
        Grant.objects.filter(user__in=(lead, member), case=f['case']).delete()
        self.nominate(f, lead, ['income'], AUTH, schedule_helpers)
        actor, case = f['actor'], f['case']
        # Who does what changed, so the fixture's current approvals and mapping are made again under it.
        analysis.review(actor, case.pk, 'source', f['source'].pk, 'Finance', 'approve', f['e']['finance_review'].pk, 'After nomination', rev(case))
        for key, purpose in analysis.PURPOSE.items():
            analysis.review(actor, case.pk, purpose, f['configs'][key].pk, 'Finance', 'approve', f['e']['finance_review'].pk, 'After nomination', rev(case))
        f['parent'] = analysis.map_source(actor, case.pk, f['source'].pk, [], rev(case))
        payload = copy.deepcopy(f['values']['detail'])
        payload['rows'] = [schedule_helpers.row(f, 'a', '-600'), schedule_helpers.row(f, 'b', '-400')]
        work = factory_schedules.start(lead, case.pk, 'SCHED-LEAD-OWN', 'income', f['parent'].pk,
                                       f['e']['income_detail'].pk, payload, 'factory-schedules', rev(case))
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        schedule = factory_schedules.schedule(work)
        self.assertIsNotNone(schedule, work.finding)
        self.assertEqual(schedule.actor_id, lead.pk)
        for other in (member, self.outsider(f)):
            with self.assertRaises(PermissionDenied):
                schedules.review(other, case.pk, schedule.pk, 'approve', f['e']['finance_review'].pk, 'Not a Finance Lead review', rev(case))
        review = schedules.review(lead, case.pk, schedule.pk, 'approve', f['e']['finance_review'].pk,
                                  'Finance Lead reviews her own schedule', rev(case))
        self.assertTrue(review.authority['self_review'])
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertEqual(work.status, 'verified', work.finding)
        with connection.cursor() as cursor:
            cursor.execute('SELECT psl_schedules_review_current(%s)', [review.pk])
            self.assertTrue(cursor.fetchone()[0])

    def test_a_finance_lead_with_no_grants_drafts_and_can_claim_their_completion_invoice(self):
        from unittest.mock import patch
        from apps.workflows import factory as invoice_line
        from tests import factory_helpers
        started = {}
        real_start = invoice_line.start

        def start_as_lead(actor, case_id, *args):
            from apps.core.models import Case
            case = Case.objects.get(pk=case_id)
            started['lead'] = lead = self.lead_of({'actor': actor, 'case': case})
            return real_start(lead, case_id, *args[:-1], rev(case))

        with patch.object(factory_helpers.factory, 'start', side_effect=start_as_lead):
            f = factory_helpers.fixture(username='lead-invoice-maker')
        lead, work = started['lead'], f['work']
        self.assertEqual(work.actor_id, lead.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertIsNotNone(work.invoice_id, work.finding)
        self.assertEqual(work.invoice.actor_id, lead.pk)
        self.assertNotIn('invoice draft', work.finding or '')
        self.assertNotEqual(work.status, 'verified')
        # The current Finance Lead may claim their own draft, without sending it.
        from apps.workflows.models import HumanTask
        from apps.workflows.factory_routing import evaluate
        task = HumanTask.objects.filter(case=f['case'], kind='factory_review', status='open').first()
        self.assertIsNotNone(task, work.finding)
        self.assertIn(lead.pk, evaluate(work)['eligible_principals'])
        self.assertEqual(factory.claim_task(lead, task.pk, task.revision).claimed_by, lead)

    def test_a_finance_lead_with_no_grants_runs_the_management_accounts_agent_step(self):
        from unittest.mock import patch
        from apps.workflows import factory_accounting
        from apps.workflows.models import HumanTask
        from tests import factory_accounting_helpers
        from tests.finance_analysis_helpers import fixture, METRICS
        started = {}
        real_start = factory_accounting.start

        def start_as_lead(actor, case_id, *args):
            from apps.core.models import Case
            case = Case.objects.get(pk=case_id)
            started['lead'] = lead = self.lead_of({'actor': actor, 'case': case})
            return real_start(lead, case_id, *args[:-1], rev(case))

        a, case, proof, _, _, source, template, _ = fixture(username='lead-accounts-maker',
                                                            recipient_username='lead-accounts-recipient')
        with patch.object(factory_accounting, 'start', side_effect=start_as_lead):
            work = factory_accounting_helpers.configured(a, case, proof, source, template, METRICS)['work']
        lead = started['lead']
        self.assertEqual(work.actor_id, lead.pk)
        factory.run_until_wait(work.pk)
        work.refresh_from_db()
        self.assertNotIn('agent work on finance', work.finding or '')
        self.assertNotIn('agent.finance', work.finding or '')
        self.assertNotEqual(work.status, 'verified')
        self.assertTrue(HumanTask.objects.filter(case=case, kind='factory_accounting_review', status='open',
                                                 context__work=work.pk).exists(), (work.status, work.finding))
