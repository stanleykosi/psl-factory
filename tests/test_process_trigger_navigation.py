from django.test import Client, TestCase, TransactionTestCase

from apps.core.factory_api.intake import STARTS
from apps.core.models import Case
from apps.workflows.models import FactoryWork
from apps.workflows.native_station_contracts import PROCESSES
from apps.workflows.process_triggers import TRIGGERS
from tests import planning_helpers
from tests.helpers import rev, setup_case
from tests.native_station_helpers import KeepsHandoffs, start_station
from tests.process_role_helpers import role_accounts


class TriggerNavigationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.case = setup_case(username='trigger-navigation-owner')

    def test_directory_routes_all_63_handoffs_to_scoped_chat_and_tracking(self):
        self.client.force_login(self.owner)
        api = self.client.get('/api/v1/processes')
        self.assertEqual(api.status_code, 200)
        rows = api.json()['items']
        self.assertEqual(len(rows), 108)
        self.assertEqual(len(STARTS), 25)
        self.assertEqual(len(TRIGGERS), 63)
        self.assertSetEqual(set(TRIGGERS), set(PROCESSES))
        self.assertSetEqual({row['process'] for row in rows if row['guide'] is not None}, set(PROCESSES))
        initial_work_count = FactoryWork.objects.count()
        for row in rows:
            guide = row['guide']
            if guide is None:
                continue
            process = row['process']
            with self.subTest(process=process):
                trigger = TRIGGERS[process]
                self.assertEqual(guide['action'], trigger.action)
                agent = 'chidi' if process.startswith('F') else 'tola'
                self.assertEqual(guide['source_url'], f'/assistant?agent={agent}&process={process}')
                self.assertEqual(guide['tracking_url'], guide['source_url'] + '&track=1')
        self.assertEqual(FactoryWork.objects.count(), initial_work_count)

    def test_project_picker_search_and_explicit_destination_preserve_record_access(self):
        from apps.identity.models import Grant

        nearby = Case.objects.create(tenant=self.case.tenant, kind='project', title='Rehearsal Budget', synthetic=True)
        other = Case.objects.create(tenant='outside-navigation', kind='project', title='Excluded Budget', synthetic=True)
        Grant.objects.bulk_create([
            Grant(case=nearby, user=self.owner, action=action)
            for action in ('case.read', 'finance.read')
        ])
        self.client.force_login(self.owner)
        source = '/api/v1/projects'
        listing = self.client.get(source)
        self.assertContains(listing, 'Rehearsal Budget')
        self.assertNotContains(listing, 'Excluded Budget')
        search = self.client.get(source, {'q': 'Rehearsal'})
        self.assertContains(search, str(nearby.pk))
        self.assertNotContains(search, str(self.case.pk))
        self.assertEqual(self.client.get(f'/api/v1/projects/{other.pk}').status_code, 404)
        self.assertIn('no-store', listing['Cache-Control'])
        self.assertEqual(self.client.post(source, {}).status_code, 405)
        self.assertEqual(Client().get(source).status_code, 401)


class TriggerTrackingTests(KeepsHandoffs, TransactionTestCase):
    def test_department_filter_tracks_exact_authorised_native_work(self):
        f = planning_helpers.fixture()
        case = f['c']
        selected = start_station(self, 'P17', f['packet'])
        sibling = start_station(self, 'P18', f['packet'])
        people = role_accounts(case)
        self.client.force_login(people['pmo_member'])
        api = f'/api/v1/projects/{case.pk}/department-handoffs'
        response = self.client.get(api, {'process': 'P17'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row['work_id'] for row in response.json()['items']], [selected.pk])
        self.assertEqual(self.client.get(api, {'process': 'B01'}).status_code, 422)
        self.assertIn(sibling.pk, [row['work_id'] for row in self.client.get(api).json()['items']])
        self.client.force_login(people['finance_head'])
        self.assertEqual(self.client.get(api, {'process': 'P17'}).json()['items'], [])
        self.assertEqual(self.client.get(f'/api/v1/work/{selected.pk}').status_code, 404)


class ManagementWorkspaceTests(TestCase):
    managers = ('pmo_head', 'finance_head', 'ceo', 'cto')

    @classmethod
    def setUpTestData(cls):
        cls.owner, cls.home = setup_case(username='management-home-owner')
        cls.other_owner, cls.project = setup_case(username='management-project-owner')
        cls.external = Case.objects.create(tenant='separate-company', title='Other company project', kind='project', synthetic=True)
        cls.operational = Case.objects.create(tenant=cls.home.tenant, title='Operational project', kind='project', synthetic=False)
        cls.people = role_accounts(cls.home)

    def test_all_four_roles_can_open_each_workspace_and_track_a_protected_process(self):
        for name, actor in self.people.items():
            with self.subTest(role=name):
                self.client.force_login(actor)
                manager = name in self.managers
                project = self.project.pk
                listing = self.client.get('/api/v1/projects')
                self.assertEqual(listing.status_code, 200)
                self.assertEqual(str(project) in {item['case_id'] for item in listing.json()['items']}, manager)
                self.assertEqual(self.client.get(f'/api/v1/projects/{project}').status_code, 200 if manager else 404)
                for outside in (self.external, self.operational):
                    self.assertEqual(self.client.get(f'/api/v1/projects/{outside.pk}').status_code, 404)

                track = self.client.get(f'/api/v1/projects/{project}/department-handoffs?process=F35')
                self.assertEqual(track.status_code, 200 if manager else 404)
                if manager:
                    self.assertFalse(track.json()['items'])

    def test_each_lead_can_open_native_department_sources_and_use_preparation_on_another_project(self):
        from apps.core.services import add_evidence
        from apps.identity.services import require
        from django.core.exceptions import PermissionDenied

        for name, line, processes in (
            ('pmo_head', 'planning/v1', ('P01', 'P04', 'P17', 'P22', 'P45', 'P51', 'P56')),
            ('finance_head', 'finance-accounts/v1', ('F02', 'F10', 'F20', 'F28', 'F31', 'F32', 'F33', 'F36')),
        ):
            with self.subTest(role=name):
                user = self.people[name]
                self.client.force_login(user)
                choices = self.client.get('/api/v1/lines/projects', {'line': line})
                self.assertContains(choices, str(self.project.pk))
                guides = {row['process']: row['guide'] for row in self.client.get('/api/v1/processes').json()['items']}
                for process in processes:
                    with self.subTest(process=process):
                        trigger = TRIGGERS[process]
                        self.assertEqual(guides[process]['action'], trigger.action)
                if name == 'pmo_head':
                    require(user, self.project, 'milestone.complete')
                else:
                    with self.assertRaises(PermissionDenied):
                        require(user, self.project, 'milestone.complete')
                for permission in ('payroll.private.read', 'hrfinance.snapshot.read', 'policy.configure'):
                    with self.assertRaises(PermissionDenied):
                        require(user, self.project, permission)
        author = self.people['pmo_head']
        incoming = add_evidence(self.other_owner, self.project.pk, 'engagement_source', 'Synthetic request', 'Client brief')
        self.client.force_login(author)
        result = self.client.post('/api/v1/work', {
            'line': 'engagement/v1', 'case_id': str(self.project.pk), 'case_revision': rev(self.project),
            'idempotency_key': 'manager-start-from-sibling-project', 'reference': 'CROSS-WORKSPACE-PMO',
            'intake': {'route': 'B', 'evidence_id': incoming.pk},
        }, content_type='application/json')
        self.assertEqual(result.status_code, 200, result.content)
        self.assertTrue(FactoryWork.objects.filter(actor=author, case=self.project, definition='engagement/v1').exists())

    def test_revoked_management_position_loses_workspace_access(self):
        from apps.identity import teams
        from apps.identity.team_models import StaffMembership

        for key in ('pmo_head', 'ceo'):
            actor = self.people[key]
            position = StaffMembership.objects.get(user=actor, case=self.home)
            teams.revoke(position.invitation.authority.user, self.home.pk, position.pk, 'Synthetic position ended.')
            self.client.force_login(actor)
            self.assertIn(self.client.get(f'/api/v1/projects/{self.project.pk}').status_code, (401, 404))
