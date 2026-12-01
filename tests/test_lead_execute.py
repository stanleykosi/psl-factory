"""Leads run their department: `factory.execute` follows the lead's own department and nothing else."""
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from apps.identity import intake, scope_moves, teams
from apps.identity.actions import ACTIONS
from apps.identity.models import Grant
from apps.workflows import factory


class LeadExecuteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        root = users.create_superuser('lead-exec-root')
        admin = users.create_user('lead-exec-admin')
        intake.provision(root, admin, 'lead-exec', {
            'format': 'psl.tenant-access/v3', 'create_cases': True, 'manage_access': True, 'kinds': ['project'],
            'allowed_actions': sorted(set(ACTIONS)), 'initial_actions': sorted(set(ACTIONS)),
            'classification': 'synthetic',
            'staff_lifecycle': {'invite_minutes': 60, 'allow_invite': True, 'allow_deactivation': True,
                                'allow_profile_edit': True, 'allow_roster': True},
        }, timezone.now() + timedelta(days=1), True, 'Synthetic lead execution fixture.')
        cls.case = intake.create_case(admin, 'lead-exec', 'LEAD-EXEC', 'Lead execution project', 'project')
        cls.pmo = users.create_user('lead-exec-pmo')
        cls.finance = users.create_user('lead-exec-finance')
        cls.pm = users.create_user('lead-exec-pm')
        cls.ceo = users.create_user('lead-exec-ceo')
        for action in ('case.read', 'factory.read', 'factory.execute', 'issue.read', 'finance.read'):
            Grant.objects.create(case=cls.case, user=cls.pm, action=action)
        for user, role, name in ((cls.pmo, 'pmo-lead', 'Project management'), (cls.finance, 'finance-lead', 'Finance'),
                                 (cls.ceo, 'ceo', None)):
            team = teams.create_team(admin, cls.case.pk, role, name) if name else None
            cls.case.refresh_from_db()
            Grant.objects.create(case=cls.case, user=user, action='case.read')
            mode, team_id = ('lead', team.pk) if team else ('standalone', None)
            preview = scope_moves.prepare(admin, cls.case, user.pk, role, mode, team_id)
            scope_moves.apply(admin, cls.case.pk, user.pk, role, mode, team_id, preview['fingerprint'],
                              str(uuid4()), 'Synthetic lead')

    def allowed(self, user, line):
        factory.access(user, self.case, 'factory.execute', line)

    def test_the_pmo_lead_runs_pmo_and_delivery_lines(self):
        for line in ('pmo-issues/v1', 'delivery-release/v1', 'pmo-weekly-report/v1'):
            self.allowed(self.pmo, line)

    def test_the_finance_lead_runs_finance_lines(self):
        for line in ('finance-forecast/v1', 'finance-schedules/v1', 'finance-ppe/v1'):
            self.allowed(self.finance, line)

    def test_a_lead_cannot_run_the_other_departments_lines(self):
        for line in ('finance-schedules/v1', 'finance-ppe/v1', 'finance-ledger/v1'):
            with self.assertRaises(PermissionDenied, msg=line):
                self.allowed(self.pmo, line)
        for line in ('pmo-issues/v1', 'delivery-release/v1', 'pmo-weekly-report/v1', 'engagement/v1'):
            with self.assertRaises(PermissionDenied, msg=line):
                self.allowed(self.finance, line)

    def test_bu_totals_and_payroll_stay_closed_to_both_leads(self):
        for user in (self.pmo, self.finance):
            for line in ('finance-bu/v1', 'finance-payroll/v1'):
                with self.assertRaises(PermissionDenied, msg=(user.username, line)):
                    self.allowed(user, line)

    def test_a_project_manager_is_unchanged(self):
        self.allowed(self.pm, 'pmo-issues/v1')
        with self.assertRaises(PermissionDenied):
            self.allowed(self.pm, 'finance-schedules/v1')
        with self.assertRaises(PermissionDenied):
            self.allowed(self.pm, 'finance-bu/v1')

    def test_the_ceo_may_start_and_run_every_ordinary_line_but_not_bu_or_payroll(self):
        for line in ('pmo-issues/v1', 'finance-schedules/v1', 'delivery-release/v1', 'finance-forecast/v1'):
            factory.access(self.ceo, self.case, 'factory.start', line)
            self.allowed(self.ceo, line)
        for line in ('finance-bu/v1', 'finance-payroll/v1'):
            with self.assertRaises(PermissionDenied, msg=line):
                factory.access(self.ceo, self.case, 'factory.start', line)
            with self.assertRaises(PermissionDenied, msg=line):
                self.allowed(self.ceo, line)

    def test_the_ceo_gains_no_decision_or_publishing_authority(self):
        from apps.identity.services import require
        for action in ('document.publish', 'decision.record', 'policy.configure', 'factory.manage', 'bu.private.read'):
            with self.assertRaises(PermissionDenied, msg=action):
                require(self.ceo, self.case, action)
