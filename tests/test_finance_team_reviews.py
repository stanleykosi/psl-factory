"""The Finance Lead assigns Finance reviews to a member of her own team (decision of 2 Dec 2026).

Real services and PostgreSQL. The Finance Lead invites the member through the team invitation service; the member accepts.
The lead assigns a schedule, a fixed asset schedule, an invoice and an accounting review across projects of her
organisation; the member decides each through the API under the review's own policy and independence checks.
"""
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import Client, TestCase
from django.utils import timezone
from jsonschema import Draft202012Validator, FormatChecker

from apps.core.factory_api.urls import contract
from apps.identity import finance_review_assignment, intake, role_factory_decisions, role_native_decisions, staff, teams
from apps.identity.team_models import StaffAssignment, StaffMembership
from apps.policy.services import active_component, register_reference
from tests.helpers import activate, rev


PASSWORD = 'Synthetic Finance team review 42!'
TENANT = 'test-tenant'


class FinanceTeamReviewTests(TestCase):
    def organisation(self):
        """A Finance team in the fixtures' organisation: its lead (Ada) invites a member through the team invitation."""
        users = get_user_model().objects
        root = users.create_superuser('finance-team-root-' + uuid4().hex[:6])
        self.admin = users.create_user('finance-team-admin-' + uuid4().hex[:6])
        access = sorted(role_native_decisions.SCHEDULE_ACTIONS)
        intake.provision(root, self.admin, TENANT, {
            'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
            'allowed_actions': access, 'initial_actions': access, 'classification': 'synthetic',
            'staff_lifecycle': {'invite_minutes': 30, 'allow_invite': True, 'allow_deactivation': True,
                                'allow_profile_edit': True, 'allow_roster': True}},
            timezone.now() + timedelta(hours=2), True, 'Synthetic Finance team authority')
        self.home = intake.create_case(self.admin, TENANT, 'finance-home-' + uuid4().hex[:6], 'Finance home', 'project')
        finance = teams.create_team(self.admin, self.home.pk, 'finance-lead', 'Finance')
        other = teams.create_team(self.admin, self.home.pk, 'finance-lead', 'Finance two')
        self.ada = self.admit(self.admin, 'finance-lead', 'lead', finance)
        # The Finance Lead invites her own team member through the product's team invitation service.
        self.member = self.admit(self.ada.user, 'finance-lead', 'member', finance)
        self.outsider_lead = self.admit(self.admin, 'finance-lead', 'lead', other)
        self.outsider = self.admit(self.outsider_lead.user, 'finance-lead', 'member', other)
        self.pmo_lead = self.admit(self.admin, 'pmo-lead', 'lead', teams.create_team(self.admin, self.home.pk, 'pmo-lead', 'PMO'))
        self.hr = self.admit(self.admin, 'hr', 'lead', teams.create_team(self.admin, self.home.pk, 'hr', 'HR'))
        self.assertEqual((self.member.mode, self.member.team_id, self.member.invitation.inviting_membership_id),
                         ('member', finance.pk, self.ada.pk))

    def admit(self, actor, role, mode, team):
        name = f'synthetic-{role}-{mode}-' + uuid4().hex[:8]
        _, token = staff.invite_person(actor, self.home.pk, name, name, f'{name}@example.test', rev(self.home),
                                       role=role, mode=mode, team_id=team.pk)
        return StaffMembership.objects.select_related('user').get(user=staff.accept(token, PASSWORD, role_required=True))

    def nominate(self, actor, case, evidence, user):
        ref = register_reference(actor, case.pk, f'finance-team-review:{user.pk}', 'schema:psl/role-assignment/v1',
                                 {'role': 'Finance', 'user_id': user.pk}, evidence.pk)
        previous = active_component('D05.role_principal_assignments', case)
        return activate(actor, case, 'D05.role_principal_assignments', [*previous.envelope['value'], ref.ref], evidence)

    def api(self, path, data=None, *, user=None):
        client = Client()
        client.force_login(user)
        return client.get('/api/v1' + path) if data is None else client.post('/api/v1' + path, data, content_type='application/json')

    def checked(self, response, path, method='get', status=200):
        self.assertEqual(response.status_code, status, response.content[:500])
        schema = contract()['paths']['/api/v1' + path][method]['responses'][str(status)]['content']['application/json']['schema']
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(response.json())
        return response.json()

    def assign(self, case, membership, kind, target, work=None, *, user=None):
        return self.api(f'/setup/{case.pk}/finance-reviews', {'membership_id': membership.pk, 'kind': kind, 'target_id': target,
                        'work_id': work, 'expected': rev(case)}, user=user or self.ada.user)

    def refusals(self, case, kind, target, work=None):
        """Ada cannot name herself, another Finance team's member or a non-Finance person; a PMO Lead cannot assign."""
        for membership in (self.ada, self.outsider, self.hr, self.pmo_lead):
            with self.subTest(member=membership.role + ':' + membership.mode):
                self.assertEqual(self.assign(case, membership, kind, target, work).status_code, 422)
        # Refused, whether the project is not theirs to open (404) or the assignment is not theirs to make (403).
        self.assertIn(self.assign(case, self.member, kind, target, work, user=self.pmo_lead.user).status_code, (403, 404))
        self.assertIn(self.assign(case, self.member, kind, target, work, user=self.outsider.user).status_code, (403, 404))
        self.assertFalse(StaffAssignment.objects.filter(case=case).exclude(membership=self.member).exists())

    def decide(self, row, verdict='approve'):
        path = f'/role-work/{row.pk}'
        detail = self.checked(self.api(path, user=self.member.user), '/role-work/{assignment_id}')
        self.assertIsNotNone(detail['review'], detail)
        self.assertIn(verdict, detail['review']['verdicts'])
        body = {'verdict': verdict, 'note': 'Independent Finance team review', 'expected': detail['revision'],
                'case_expected': detail['case_revision'], 'token': detail['review']['token']}
        return self.checked(self.api(path + '/decision', body, user=self.member.user), '/role-work/{assignment_id}/decision', 'post')

    def on_desk(self, row):
        board = self.checked(self.api('/role-dashboard', user=self.member.user), '/role-dashboard')
        self.assertIn(row.pk, [item['id'] for item in board['decisions']])
        lead_board = self.checked(self.api('/role-dashboard', user=self.ada.user), '/role-dashboard')
        self.assertIn(row.pk, [item['id'] for item in lead_board['team_decisions']])

    def db(self, sql, value):
        with connection.cursor() as cursor:
            cursor.execute(sql, [value])
            return cursor.fetchone()[0]

    def test_schedule_review_across_projects_by_a_member_of_the_leads_own_team(self):
        from apps.finance import schedules
        from apps.policy.schedule_validators import AUTH
        from tests.schedule_helpers import fixture, inventory, policy

        f = fixture(username='team-schedule-preparer')
        self.organisation()
        actor, case, proof = f['actor'], f['case'], f['e']['policy_decision']
        self.nominate(actor, case, proof, self.member.user)
        policy(f, AUTH, {'independent_reviewer': True, 'assignments': [
            {'user_id': self.member.user_id, 'role': 'Finance', 'purposes': ['inventory']}]})
        work = inventory(f, reference='team-inventory')
        options = self.checked(self.api(f'/setup/{case.pk}/finance-reviews', user=self.ada.user), '/setup/{case_id}/finance-reviews')
        self.assertEqual([row['membership_id'] for row in options['members']], [self.member.pk])
        self.assertIn(('schedule', work.pk), [(row['kind'], row['target_id']) for row in options['reviews']])
        self.assertIn(self.api(f'/setup/{case.pk}/finance-reviews', user=self.pmo_lead.user).status_code, (403, 404))
        self.refusals(case, 'schedule', work.pk)
        made = self.checked(self.assign(case, self.member, 'schedule', work.pk), '/setup/{case_id}/finance-reviews', 'post', 201)
        row = StaffAssignment.objects.get(pk=made['assignment_id'])
        self.assertEqual((row.membership_id, row.case_id, row.actor_id), (self.member.pk, case.pk, self.ada.user_id))
        self.assertNotEqual(self.member.case_id, case.pk)
        self.on_desk(row)
        # The lead cannot decide what she assigned; the decision stays with the reviewer.
        self.assertEqual(self.api(f'/role-work/{row.pk}', user=self.ada.user).json()['review'], None)
        with self.assertRaises(PermissionDenied):
            schedules.review(self.ada.user, case.pk, work.pk, 'approve', proof.pk, 'Lead decision', rev(case))
        result = self.decide(row)
        self.assertEqual(schedules.approved(work).pk, result['review_id'])
        self.assertTrue(self.db('SELECT psl_schedules_review_current(%s)', result['review_id']))
        self.assertTrue(self.db('SELECT psl_staff_schedule_review_current(%s)', result['review_id']))
        # The cross-project assignment lapses with the lead's appointment; the approval no longer satisfies the line.
        StaffMembership.objects.filter(pk=self.ada.pk).update(active=False)
        with self.assertRaises((PermissionDenied, ValidationError)):
            schedules.approved(work)
        self.assertFalse(self.db('SELECT psl_schedules_review_current(%s)', result['review_id']))

    def test_fixed_asset_schedule_review_kind_and_native_independence(self):
        from apps.finance import ppe
        from apps.policy.ppe_validators import AUTH
        from tests.ppe_helpers import fixture, policy, prepare

        f = fixture(username='team-ppe-preparer')
        self.organisation()
        actor, case, proof = f['actor'], f['case'], f['e']['policy_decision']
        self.nominate(actor, case, proof, self.member.user)
        authority = dict(f['ppe']['authority'])
        authority['assignments'] = [*authority['assignments'],
                                    {'user_id': self.member.user_id, 'role': 'Finance', 'purposes': ['schedule']}]
        policy(f, AUTH, authority)
        # The new role assignment makes the earlier approvals out of date by design; the demo step records them again.
        from apps.core.management.commands._psl_demo_finance_reviewer import reconfirm
        from apps.finance.analysis_models import FinanceRun

        reconfirm(lambda text: None, case)
        f['parent'] = FinanceRun.objects.filter(case=case, kind='mapping').order_by('-pk').first()
        work = prepare(f, reference='team-ppe')
        self.assertEqual(work.result['status'], 'ready', work.result)
        options = self.checked(self.api(f'/setup/{case.pk}/finance-reviews', user=self.ada.user), '/setup/{case_id}/finance-reviews')
        self.assertIn(('ppe', work.pk), [(row['kind'], row['target_id']) for row in options['reviews']])
        # Only the exact fixed asset schedule: a register is not a schedule review.
        self.assertEqual(self.assign(case, self.member, 'ppe', f['register'].pk).status_code, 404)
        self.refusals(case, 'ppe', work.pk)
        row = StaffAssignment.objects.get(pk=self.checked(self.assign(case, self.member, 'ppe', work.pk),
                                                          '/setup/{case_id}/finance-reviews', 'post', 201)['assignment_id'])
        self.on_desk(row)
        self.assertEqual(self.api(f'/role-work/{row.pk}', user=self.member.user).json()['title'], 'Fixed asset schedule review')
        result = self.decide(row)
        self.assertEqual(ppe.approved(work, 'schedule').pk, result['review_id'])
        self.assertTrue(self.db('SELECT psl_ppe_review_current(%s)', result['review_id']))
        # The preparer stays refused by the native independence rule, whoever assigns.
        with self.assertRaises(PermissionDenied):
            ppe.authority(actor, work, 'schedule')

    def test_invoice_review_resumes_a_reviewer_only_hold_and_the_member_decides(self):
        from apps.finance import invoices
        from apps.finance.models import InvoiceIssue
        from apps.workflows import factory
        from apps.workflows.models import HumanTask
        from tests.factory_helpers import fixture
        from tests.obligation_helpers import factory_identified

        f = fixture(username='team-invoice-preparer')
        a, case, work = f['actor'], f['case'], f['work']
        self.organisation()
        self.nominate(a, case, f['evidence']['policy_decision'], self.member.user)
        factory.run_until_wait(work.pk)
        work = factory_identified(f)
        self.assertTrue(work.invoice_id)
        self.refusals(case, 'invoice', work.invoice_id, work.pk)
        work.refresh_from_db()
        held = work.status == 'owner_needed'
        row = StaffAssignment.objects.get(pk=self.checked(self.assign(case, self.member, 'invoice', work.invoice_id, work.pk),
                                                          '/setup/{case_id}/finance-reviews', 'post', 201)['assignment_id'])
        work.refresh_from_db()
        if held:
            self.assertEqual(work.status, 'ready')
        factory.run_until_wait(work.pk)
        self.assertFalse(HumanTask.objects.filter(case=case, kind='factory_governance', status='open',
                                                  factory_key__startswith=f'factory:{work.pk}:').exists())
        self.on_desk(row)
        result = self.decide(row)
        self.assertEqual(invoices.reviewed(work.invoice).pk, result['review_id'])
        self.assertFalse(InvoiceIssue.objects.filter(invoice=work.invoice).exists())
        # The member left the team: the review no longer counts.
        teams.revoke(self.admin, self.home.pk, self.member.pk, 'Synthetic reviewer left the Finance team')
        with self.assertRaises((ValidationError, PermissionDenied)):
            invoices.reviewed(work.invoice)

    def test_accounting_review_targets_the_exact_open_review(self):
        from apps.finance import analysis
        from apps.workflows import factory
        from apps.workflows.models import HumanTask
        from tests.factory_accounting_helpers import configured
        from tests.finance_analysis_helpers import METRICS, fixture

        a, case, proof, _, _, source, template, _ = fixture(username='team-accounting-preparer',
                                                            recipient_username='team-accounting-recipient')
        work = configured(a, case, proof, source, template, METRICS)['work']
        self.organisation()
        self.nominate(a, case, proof['policy_decision'], self.member.user)
        factory.run_until_wait(work.pk)
        task = HumanTask.objects.filter(case=case, kind='factory_accounting_review', status='open').order_by('pk').first()
        self.assertIsNotNone(task)
        packet = task.context['packet']
        # A number that is neither an open review task nor its review target is refused plainly.
        self.assertEqual(self.assign(case, self.member, 'accounting', 999999999, work.pk).status_code, 422)
        self.refusals(case, 'accounting', task.pk, work.pk)
        row = StaffAssignment.objects.get(pk=self.checked(self.assign(case, self.member, 'accounting', task.pk, work.pk),
                                                          '/setup/{case_id}/finance-reviews', 'post', 201)['assignment_id'])
        self.assertEqual(row.factory_subject, packet['target'])
        factory.run_until_wait(work.pk)
        self.on_desk(row)
        result = self.decide(row)
        approved = analysis.current_review(case, packet['purpose'], **{packet['subject'] + '_id': packet['target']})
        self.assertEqual((approved['id'], approved['valid']), (result['review_id'], True))
        self.assertTrue(self.db('SELECT psl_schedules_finance_review_current(%s)', result['review_id']))

    def test_admin_path_keeps_the_same_project_rule(self):
        from tests.schedule_helpers import fixture, inventory

        from apps.identity.models import Grant

        f = fixture(username='team-admin-preparer')
        self.organisation()
        work = inventory(f, reference='admin-inventory')
        Grant.objects.create(user=self.admin, case=f['case'], action='case.read')
        # A delegated Admin still assigns only to a member on the same project.
        with self.assertRaises(StaffMembership.DoesNotExist):
            role_native_decisions.assign(self.admin, f['case'].pk, self.member.pk, 'schedule', work.pk, rev(f['case']))
        with self.assertRaises(ValidationError):
            role_native_decisions.assign(self.admin, f['case'].pk, self.member.pk, 'payroll', work.pk, rev(f['case']))

    def test_preparer_refusal_and_database_guard(self):
        from tests.schedule_helpers import fixture, inventory

        f = fixture(username='team-guard-preparer')
        self.organisation()
        work = inventory(f, reference='guard-inventory')
        with self.assertRaises(ValidationError):
            finance_review_assignment.refuse_preparer(self.member, [None, self.member.user_id])
        # The database refuses a cross-project Finance assignment that a current lead of the member's team did not make.
        for actor in (self.outsider_lead.user, self.admin):
            with self.subTest(actor=actor.username), self.assertRaises(DatabaseError), transaction.atomic():
                StaffAssignment.objects.create(case=f['case'], membership=self.member, schedule=work, actor=actor)
        StaffAssignment.objects.create(case=f['case'], membership=self.member, schedule=work, actor=self.ada.user)
        with self.assertRaises(DatabaseError), transaction.atomic():
            StaffAssignment.objects.create(case=f['case'], membership=self.hr, schedule=work, actor=self.ada.user)


class FinanceTeamGuardDriftTests(TestCase):
    """The migration's rewritten database checks are the live definitions."""

    def definition(self, signature):
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_get_functiondef(%s::regprocedure)', [signature])
            return cursor.fetchone()[0]

    def test_live_guards_match_the_migration(self):
        from importlib import import_module

        migration = import_module('apps.workflows.migrations.0108_finance_team_review_assignments')
        for signature, before, after in migration.CHECKS:
            with self.subTest(signature=signature):
                text = self.definition(signature)
                self.assertIn(after, text)
        self.assertIn("'ppe_schedule'", self.definition('psl_staff_assignment_guard()'))
        self.assertEqual(finance_review_assignment.KINDS, ('schedule', 'ppe', 'invoice', 'accounting'))
        self.assertEqual(finance_review_assignment.FACTORY_KINDS, ('invoice', 'accounting'))
        self.assertIn("NEW.factory_kind IN ('invoice','accounting')", self.definition('psl_staff_assignment_guard()'))
        self.assertEqual(set(role_factory_decisions.LINES) & set(finance_review_assignment.FACTORY_KINDS),
                         set(finance_review_assignment.FACTORY_KINDS))
