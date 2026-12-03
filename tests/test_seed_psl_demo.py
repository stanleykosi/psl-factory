"""The PSL design demo seed: people, clients and four projects, all through real services."""
import os
import stat
import tempfile
from io import StringIO
import time
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase

from apps.core.models import Case, Evidence
from apps.identity.team_models import StaffMembership
from apps.pmo.costing_models import CostingRule, CostingRun
from apps.pmo.engagement import Identifier
from apps.pmo.issues import Issue
from apps.pmo.models import (Baseline, CommercialDecision, Milestone, RFPAssignment, RFPCase, RFPDisposition, RFPReview,
                             RFPSubmission)
from apps.workflows.models import FactoryWork

LAGOON, DELTA, KORA, SABI = ('Lagoon Health · patient app', 'Delta Foods · ordering app',
                              'Kora Logistics · fleet tracker', 'Sabi Market · web store')
SIGN_IN = {'tunde': 'tunde.bello', 'chinedu': 'chinedu.okeke', 'kemi': 'kemi.adebayo', 'ada': 'ada.okafor',
           'folake': 'folake.bello', 'ngozi': 'ngozi.adeyemi', 'amaka': 'amaka.obi'}
PROJECTS_SEEN = {
    'tunde': {LAGOON, KORA, SABI}, 'chinedu': {DELTA, SABI}, 'kemi': {LAGOON, DELTA, KORA, SABI},
    'ada': {LAGOON, DELTA, KORA, SABI}, 'folake': {LAGOON, DELTA, KORA, SABI}, 'ngozi': {LAGOON}, 'amaka': {LAGOON},
}
POSITIONS = {'tunde': [], 'chinedu': [], 'kemi': ['PMO Lead'], 'ada': ['Finance Lead'], 'folake': ['CEO'],
             'ngozi': ['HR'], 'amaka': ['Human resources']}
# Work each person has in flight (the Active work queue): the PMs' own lines and everything the PMO Lead oversees.
ACTIVE_WORK = {'tunde': 4, 'chinedu': 1, 'kemi': 5, 'ada': 0, 'folake': 0, 'ngozi': 0, 'amaka': 0}


def slow_clock(case):
    """Run a test with the read deadlines (8 seconds) stretched twentyfold.

    The demo now holds dozens of projects and work items, and these reads stop at a wall-clock deadline: on a loaded
    test machine they would return "limited" pages. The checks themselves are unchanged.
    """
    real = time.monotonic
    for target in ('time.monotonic', 'apps.core.project_list.monotonic', 'apps.core.factory_api.work.monotonic'):
        patcher = patch(target, lambda: real() / 20)
        patcher.start()
        case.addCleanup(patcher.stop)


class SeedPslDemoTests(TestCase):
    def setUp(self):
        slow_clock(self)

    @classmethod
    def setUpTestData(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.credentials = Path(cls.folder.name) / 'people.txt'
        cls.out = StringIO()
        call_command('seed_psl_demo', credentials_file=str(cls.credentials), stdout=cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()
        super().tearDownClass()

    def client_for(self, key):
        client = Client()
        client.force_login(get_user_model().objects.get(username=SIGN_IN[key] + '@psl-demo.test'))
        return client

    def case(self, title):
        return Case.objects.get(tenant='psl-demo', title=title)

    def test_the_four_projects_exist_as_synthetic_workspaces(self):
        cases = Case.objects.filter(tenant='psl-demo')
        # The line projects (seed_demo_lines) come on top of the four journey projects.
        self.assertTrue({LAGOON, DELTA, KORA, SABI} <= {case.title for case in cases})
        self.assertTrue(all(case.synthetic and case.kind == 'project' for case in cases))
        self.assertNotIn('password', self.out.getvalue().lower())

    def test_credentials_file_holds_only_sign_in_names_and_passwords(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.credentials).st_mode), 0o600)
        rows = [line.split(' ') for line in self.credentials.read_text().splitlines()]
        self.assertEqual({row[0] for row in rows}, {name + '@psl-demo.test' for name in SIGN_IN.values()})
        self.assertTrue(all(len(row) == 2 and len(row[1]) >= 20 for row in rows))
        self.assertEqual(len({row[1] for row in rows}), len(rows))
        for name, password in rows:
            self.assertTrue(Client().login(username=name, password=password), name)
            self.assertNotIn(password, self.out.getvalue())

    def all_projects(self, client, key):
        """Every project row, following next_cursor (the list serves 10 a page)."""
        items, cursor = [], None
        for _ in range(20):
            page = client.get('/api/v1/projects', {'cursor': cursor} if cursor else {})
            self.assertEqual(page.status_code, 200, key)
            items += page.json()['items']
            cursor = page.json()['next_cursor']
            if not cursor:
                return items
        self.fail(f'{key}: more than 20 project pages')

    def test_each_person_sees_the_expected_projects_and_work(self):
        for key in SIGN_IN:
            client = self.client_for(key)
            me = client.get('/api/v1/me')
            self.assertEqual(me.status_code, 200, key)
            # The PMO Lead is placed in each escalation workspace she decides on; /me lists the position once.
            self.assertEqual([item['name'] for item in me.json()['positions']], POSITIONS[key], key)
            items = self.all_projects(client, key)
            self.assertTrue(PROJECTS_SEEN[key] <= {item['title'] for item in items}, key)
            self.assertTrue(all(item['sample'] for item in items), key)
            work = client.get('/api/v1/work?queue=needs_me')
            self.assertEqual(work.status_code, 200, key)
            active = client.get('/api/v1/work?queue=active')
            self.assertGreaterEqual(active.json()['total'] or 0, ACTIVE_WORK[key], key)

    def test_project_managers_show_on_every_project_but_sabi(self):
        for key in ('kemi', 'tunde', 'chinedu'):
            expected = {LAGOON: 'Tunde Bello', DELTA: 'Chinedu Okeke', KORA: 'Tunde Bello', SABI: None}
            rows = {item['title']: item['manager'] for item in self.all_projects(self.client_for(key), key)
                    if item['title'] in expected}
            self.assertEqual(rows, {title: expected[title] for title in rows}, key)
            self.assertTrue(rows, key)

    def test_pmo_lead_can_assign_the_sabi_pm_through_the_live_api(self):
        client, sabi = self.client_for('kemi'), self.case(SABI)
        pending = client.get('/api/v1/received-bids/assignments')
        self.assertEqual([item['case_id'] for item in pending.json()['items']], [str(sabi.pk)])
        detail = client.get(f'/api/v1/received-bids/{sabi.pk}/assignment').json()
        self.assertEqual(detail['roles'], ['PMO Lead'])
        self.assertEqual({person['label'] for person in detail['nominees']}, {'Tunde Bello', 'Chinedu Okeke'})
        tunde = next(person for person in detail['nominees'] if person['label'] == 'Tunde Bello')
        response = client.post(f'/api/v1/received-bids/{sabi.pk}/assignment', {
            'intake': detail['bid']['intake_id'], 'revision': detail['bid']['revision'], 'candidate': tunde['id'],
            'role': 'PMO Lead', 'reason': 'Tunde has capacity for this bid', 'evidence': detail['proofs'][0]['id'],
        }, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['person_id'], tunde['id'])

    def test_pmo_lead_has_the_weekly_report_review_in_my_work(self):
        dashboard = self.client_for('kemi').get('/api/v1/role-dashboard').json()
        lagoon = [row for row in dashboard['decisions'] if row['workspace'] == LAGOON]
        # The report review, and the client escalation she decides as PMO Lead.
        self.assertEqual(sorted(row['title'] for row in lagoon), ['Client escalation', 'Document review'])
        review = next(row for row in lagoon if row['title'] == 'Document review')
        detail = self.client_for('kemi').get(f'/api/v1/role-work/{review["id"]}')
        self.assertEqual(detail.json()['review']['verdicts'], ['approve'])
        needs = self.client_for('kemi').get('/api/v1/work?queue=needs_me&limit=50').json()
        self.assertIn(('pmo-weekly-report/v1', 'Awaiting PMO Lead review'),
                      [(row['line'], row['status_label']) for row in needs['items']])
        report = FactoryWork.objects.get(definition='pmo-weekly-report/v1')
        self.assertEqual((report.case.title, report.status), (LAGOON, 'waiting'))
        for key in ('tunde', 'chinedu', 'ada', 'ngozi', 'amaka'):
            decisions = self.client_for(key).get('/api/v1/role-dashboard').json()['decisions']
            self.assertEqual([row for row in decisions if row['workspace'] == LAGOON], [], key)

    def journey(self, title):
        client = self.client_for('kemi')
        items = client.get(f'/api/v1/projects/{self.case(title).pk}').json()['items']
        return [(item['line'], item['state']) for item in items]

    def test_each_project_journey_lists_its_real_history_in_order(self):
        history = [('RFP response and project handoff', 'Verified'),
                   ('Engagement identity and planning handoff', 'Verified')]
        signed = history + [('Planning and delivery handoff', 'Verified'),
                            ('Costing and commercial submission', 'Verified'),
                            ('Delivery gates and release evidence', 'Waiting')]
        self.assertEqual(self.journey(SABI), [])
        # Kora stops at the costing approval; its planning handoff waits for a signed SOW baseline.
        self.assertEqual(self.journey(KORA), history + [('Planning and delivery handoff', 'Needs attention'),
                                                        ('Costing and commercial submission', 'Waiting')])
        self.assertEqual(self.journey(DELTA), signed + [('Issue investigation and owner follow-up', 'Verified')])
        self.assertEqual(self.journey(LAGOON), signed + [('Reviewed weekly client report', 'Waiting'),
                         ('Escalation decisions and verified communication', 'Ready to continue')])

    def test_history_runs_through_the_bid_engagement_planning_and_costing_records(self):
        for title in (KORA, DELTA, LAGOON):
            case = self.case(title)
            disposition = RFPDisposition.objects.get(rfp__case=case)
            self.assertEqual(disposition.kind, 'route_a', title)
            self.assertEqual(RFPSubmission.objects.get(response__rfp__case=case).outcomes.get().result, 'won', title)
            self.assertEqual(RFPAssignment.objects.get(intake__rfp__case=case).role, 'PMO Lead', title)
            self.assertTrue(Identifier.objects.filter(case=case).exists(), title)
            self.assertEqual(CostingRun.objects.get(case=case).result['status'], 'known', title)
        # The bid is reviewed, costed and sent before the project contract: the PM and the PMO Lead log the
        # engineering review for the placeholder engineering lead (D-214), never a separate login.
        for title in (KORA, DELTA, LAGOON):
            review = RFPReview.objects.get(response__rfp__case=self.case(title), role='Engineering Lead')
            self.assertIn('Placeholder engineering lead (D-214)', review.note)
            self.assertEqual(review.actor.username.split('@')[0], 'tunde.bello' if title != DELTA else 'chinedu.okeke')

    def test_costing_uses_the_labelled_template_rule_and_placeholder_roles(self):
        for title in (KORA, DELTA, LAGOON):
            case = self.case(title)
            rule = CostingRule.objects.get(case=case)
            parameter = Evidence.objects.get(pk=rule.payload['parameters'][0]['evidence_id'])
            self.assertIn('Template costing rule (D-214)', parameter.body)
            policy = Evidence.objects.filter(case=case, kind='policy_decision').order_by('pk').first()
            self.assertIn('Placeholder engineering lead (D-214)', policy.body)
            self.assertIn('Template costing rule (D-214)', policy.body)
        placeholder = get_user_model().objects.get(username='psl-demo-placeholder-engineering-lead')
        self.assertEqual(placeholder.first_name, 'Placeholder engineering lead (D-214)')
        self.assertFalse(placeholder.has_usable_password())

    def test_kora_costing_waits_for_its_approvals_after_the_pm(self):
        work = FactoryWork.objects.get(case=self.case(KORA), definition='commercial/v1')
        self.assertEqual(work.status, 'waiting')
        self.assertIn('PM, then PMO Lead, then CEO', work.finding)
        decisions = CommercialDecision.objects.filter(revision__dossier__case=self.case(KORA),
                                                      revision__previous__isnull=False)
        self.assertEqual([(item.role, item.verdict) for item in decisions], [('PM', 'approve')])
        # 3 Dec 2026: the PMO Lead approves next, as her role; the CEO approves last, so her queue does not hold it yet.
        kemi = self.client_for('kemi').get('/api/v1/work?queue=needs_me&limit=50').json()['items']
        self.assertIn(work.pk, [row['id'] for row in kemi if row['line'] == 'commercial/v1'])
        needs = self.client_for('folake').get('/api/v1/work?queue=needs_me&limit=50').json()['items']
        self.assertEqual([row for row in needs if row['line'] in ('commercial/v1', 'pmo-weekly-report/v1')], [])

    def test_signed_baselines_milestones_issue_and_unassigned_bid(self):
        for title in (LAGOON, DELTA):
            self.assertTrue(Baseline.objects.get(case=self.case(title)).signed_id, title)
        for title in (KORA, SABI):
            self.assertFalse(Baseline.objects.filter(case=self.case(title), signed__isnull=False).exists(), title)
        self.assertEqual(list(Milestone.objects.filter(case=self.case(LAGOON)).order_by('pk').values_list('name', flat=True)),
                         ['Kick-off', 'UAT sign-off'])
        self.assertFalse(Milestone.objects.filter(case=self.case(DELTA)).exists())
        self.assertEqual(Issue.objects.get(case=self.case(LAGOON), reference='ISS-0233').current.status, 'Open')
        sabi = RFPCase.objects.get(case=self.case(SABI))
        self.assertTrue(sabi.current_intake_id)
        self.assertFalse(RFPAssignment.objects.filter(intake__rfp=sabi).exists())

    def test_money_terms_come_from_the_design_fixture(self):
        client = self.client_for('ada')
        lagoon = self.case(LAGOON)
        rows = client.get(f'/api/v1/projects/{lagoon.pk}/money').json()
        stages = {row['label']: (row['amount'], row['due_date']) for row in rows['items'] if row['contract_stage']}
        self.assertEqual(stages['Signed agreement'], ('3000000.00', '2026-10-30'))
        self.assertEqual(stages['User acceptance testing'], ('4250000.00', '2026-11-10'))

    def test_staff_roles_use_the_real_staff_memberships(self):
        roles = {(item.user.username.split('@')[0], item.role, item.mode)
                 for item in StaffMembership.objects.select_related('user').filter(active=True)}
        self.assertEqual(roles, {('kemi.adebayo', 'pmo-lead', 'lead'), ('ada.okafor', 'finance-lead', 'lead'),
                                 ('folake.bello', 'ceo', 'standalone'), ('ngozi.adeyemi', 'hr', 'lead'),
                                 ('amaka.obi', 'hr', 'member')})

    def test_a_second_run_is_refused_and_nothing_changes(self):
        before = (Case.objects.count(), get_user_model().objects.count())
        with self.assertRaises(CommandError):
            call_command('seed_psl_demo', credentials_file=str(Path(self.folder.name) / 'again.txt'),
                         stdout=StringIO())
        self.assertFalse((Path(self.folder.name) / 'again.txt').exists())
        self.assertEqual((Case.objects.count(), get_user_model().objects.count()), before)
