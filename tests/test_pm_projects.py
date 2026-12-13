"""2 Dec 2026: a PMO member's own project grants keep counting on the projects they manage, for PMO work only.

Real services and PostgreSQL. People are placed into their roles through a reviewed scope move, and the project manager is
named through the project's role assignment (D05), as in production.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from apps.core.services import add_evidence
from apps.identity import intake, teams
from apps.identity.actions import ACTIONS
from apps.identity.factory_access import ROLE_LINES, project_actions
from apps.identity.models import Grant
from apps.identity.pm_projects import PM_PROJECT_ACTIONS
from apps.identity.services import require, visible_cases
from apps.policy.role_assignments import draft
from apps.policy.services import transition
from tests.test_lines_by_role import BID, MEMBER, organisation, place

# Actions outside the PMO's work, independently listed: Finance authority, HR and payroll, BU, policy and access.
OUTSIDE = ('finance.invoice.issue', 'finance.invoice.review', 'finance.billing.prepare', 'finance.cash.record',
           'payroll.read', 'payroll.private.read', 'hrfinance.read', 'bu.read', 'ledger.read', 'policy.configure',
           'delivery.finance_confirm', 'rfp.assign', 'rfp.intake')
FINANCE_LINES = {'finance-ledger/v1', 'finance-schedules/v1', 'finance-ppe/v1', 'finance-forecast/v1',
                 'finance-accounts/v1', 'finance-bu/v1', 'finance-payroll/v1', 'pmo-leadership-report/v1'}


def name_roles(admin, case, rows):
    proof = add_evidence(admin, case.pk, 'policy_decision', 'Synthetic role assignment (test)', 'synthetic:test')
    config = draft(admin, case.pk, rows, proof.pk, timezone.now() - timedelta(seconds=1))
    transition(admin, config.pk, 'validated')
    transition(admin, config.pk, 'active')


class ManagedProjectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.root, cls.admin, home = organisation('pm-projects')
        cls.home = home
        team = teams.create_team(cls.admin, home.pk, 'pmo-lead', 'Project management')
        cls.managed = intake.create_case(cls.admin, 'pm-projects', 'PM-MANAGED', 'Synthetic managed project', 'project')
        cls.other = intake.create_case(cls.admin, 'pm-projects', 'PM-OTHER', 'Synthetic other project', 'project')
        cls.pm = users.create_user('pm-member')
        cls.lead = users.create_user('pm-lead')
        for user in (cls.pm, cls.lead):
            # Project grants from before the staff role, on both projects: every action, as the demo's builders gave.
            for case in (cls.managed, cls.other):
                Grant.objects.bulk_create([Grant(case=case, user=user, action=action) for action in ACTIONS])
        place(cls.admin, home, cls.pm, 'pmo-lead', 'member', team)
        place(cls.admin, home, cls.lead, 'pmo-lead', 'lead', team)
        name_roles(cls.admin, cls.managed, [{'role': 'PM', 'user_id': cls.pm.pk}, {'role': 'PM', 'user_id': cls.lead.pk}])
        name_roles(cls.admin, cls.other, [{'role': 'PMO Lead', 'user_id': cls.pm.pk}])

    def fresh(self, user):
        # A request loads the person afresh; the managed projects are kept on the loaded object.
        return get_user_model().objects.get(pk=user.pk)

    def allowed(self, user, case, action):
        try:
            require(self.fresh(user), case, action)
        except PermissionDenied:
            return False
        return True

    def test_the_pm_keeps_pmo_work_on_the_project_they_manage(self):
        for action in ('case.read', 'factory.start', 'evidence.add', 'issue.manage', 'meeting.record', 'change.decide',
                       'delivery.manage', 'report.draft', 'document.publish', 'baseline.sign', 'finance.read',
                       'agent.issues', 'agent.delivery'):
            self.assertTrue(self.allowed(self.pm, self.managed, action), action)
        self.assertIn(self.managed, visible_cases(self.fresh(self.pm)))
        actions = project_actions(self.fresh(self.pm), self.managed)
        self.assertIn('factory.start', actions)
        self.assertLessEqual(actions - PM_PROJECT_ACTIONS, set())

    def test_actions_outside_the_pmo_stay_closed_even_where_a_grant_is_stored(self):
        for action in OUTSIDE:
            self.assertTrue(Grant.objects.filter(case=self.managed, user=self.pm, action=action, active=True).exists())
            self.assertNotIn(action, PM_PROJECT_ACTIONS)
            self.assertFalse(self.allowed(self.pm, self.managed, action), action)

    def test_the_pm_completes_milestones_on_the_project_they_manage_only(self):
        self.assertTrue(self.allowed(self.pm, self.managed, 'milestone.complete'))
        self.assertFalse(self.allowed(self.pm, self.other, 'milestone.complete'))

    def test_backfill_preserves_exact_staff_scope_and_completes_separate_project(self):
        from importlib import import_module
        from apps.identity.pm_projects import managed_cases, store_missing_grants

        name_roles(self.admin, self.home, [{'role': 'PM', 'user_id': self.pm.pk}])
        pm = self.fresh(self.pm)
        self.assertIn(self.home.pk, managed_cases(pm))
        grants = Grant.objects.filter(user=pm, case=self.home, active=True)
        self.assertFalse(grants.exists())
        project = intake.create_case(self.admin, 'pm-projects', 'PM-NEW', 'Separate project', 'project')
        name_roles(self.admin, project, [{'role': 'PM', 'user_id': pm.pk}])
        migrate = import_module('apps.identity.migrations.0024_pm_milestone_completion_grants').store
        migrate(None, None)
        migrate(None, None)
        self.assertEqual(store_missing_grants(self.home, pm), [])
        self.assertFalse(grants.exists())
        self.assertEqual(Grant.objects.filter(case=project, user=pm, action='milestone.complete', active=True).count(), 1)
        self.assertFalse(self.allowed(pm, project, 'finance.invoice.issue'))

    def test_grants_on_a_project_they_do_not_manage_stay_off(self):
        for action in ('case.read', 'factory.start', 'issue.manage'):
            self.assertFalse(self.allowed(self.pm, self.other, action), action)
        self.assertNotIn(self.other, visible_cases(self.fresh(self.pm)))
        self.assertEqual(project_actions(self.fresh(self.pm), self.other) & {'factory.start', 'issue.manage'}, set())

    def test_start_work_offers_the_member_lines_from_the_managed_project(self):
        self.client.force_login(self.pm)
        listed = {row['key'] for row in self.client.get('/api/v1/lines').json()['items']}
        # Every member line but the received bid, which needs authority to open a new workspace.
        self.assertEqual(listed, MEMBER - {BID})
        self.assertEqual(listed & FINANCE_LINES, set())
        self.assertLessEqual(listed, ROLE_LINES[('pmo-lead', 'member')])
        projects = self.client.get('/api/v1/lines/projects', {'line': 'pmo-issues/v1'}).json()
        self.assertEqual([item['case_id'] for item in projects['items']], [str(self.managed.pk)])

    def test_naming_someone_else_pm_closes_the_project_on_the_next_read(self):
        self.assertTrue(self.allowed(self.pm, self.managed, 'issue.manage'))
        name_roles(self.admin, self.managed, [{'role': 'PM', 'user_id': self.lead.pk}])
        self.assertFalse(self.allowed(self.pm, self.managed, 'issue.manage'))
        self.assertNotIn(self.managed, visible_cases(self.fresh(self.pm)))

    def test_a_pmo_lead_named_pm_keeps_the_lead_rules(self):
        # The lead's own role decides for her; her stored project grants do not come back by being named PM.
        self.assertFalse(self.allowed(self.lead, self.managed, 'baseline.sign'))
        self.assertFalse(self.allowed(self.lead, self.managed, 'issue.manage'))
        self.assertTrue(self.allowed(self.lead, self.managed, 'issue.read'))

    def test_the_pmo_lead_is_offered_the_invoice_from_a_completed_milestone_without_finance_authority(self):
        self.client.force_login(self.lead)
        listed = {row['key'] for row in self.client.get('/api/v1/lines').json()['items']}
        self.assertIn('pmo-finance/v1', listed)
        for action in ('finance.read', 'factory.start'):
            self.assertTrue(self.allowed(self.lead, self.other, action), action)
        for action in ('finance.billing.prepare', 'finance.invoice.draft', 'finance.invoice.review',
                       'finance.invoice.issue', 'finance.invoice.deliver', 'finance.cash.record', 'finance.review'):
            self.assertFalse(self.allowed(self.lead, self.other, action), action)

    def test_the_pm_can_ask_the_project_assistant_about_the_project_they_manage_only(self):
        # 3 Dec 2026: Tola, the project management assistant, opens on the PM's own project and on no other; the
        # Finance and HR assistants stay closed to a PMO member.
        from apps.agents.assistant import cases_for

        self.assertIn(self.managed, cases_for(self.fresh(self.pm), 'tola'))
        self.assertNotIn(self.other, cases_for(self.fresh(self.pm), 'tola'))
        self.assertNotIn(self.managed, cases_for(self.fresh(self.pm), 'chidi'))
        self.assertNotIn(self.managed, cases_for(self.fresh(self.pm), 'zainab'))
        name_roles(self.admin, self.managed, [{'role': 'PM', 'user_id': self.lead.pk}])
        self.assertNotIn(self.managed, cases_for(self.fresh(self.pm), 'tola'))

    def test_screens_find_a_lead_s_organisation_projects_and_keep_a_member_to_their_own(self):
        # 3 Dec 2026: the closure and document screens look a project up through `readable_cases`: a PMO Lead finds every
        # project in the organisation through the role, a member only what they manage; each action still checks itself.
        from apps.identity.factory_access import readable_cases

        self.assertIn(self.other, readable_cases(self.fresh(self.lead)))
        self.assertNotIn(self.other, visible_cases(self.fresh(self.lead)))
        self.assertNotIn(self.other, readable_cases(self.fresh(self.pm)))
