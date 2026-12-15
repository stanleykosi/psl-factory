"""Exercise the staff shell and project navigation through the live Next API contract."""
from django.core.exceptions import ValidationError
from django.test import Client, TestCase

from apps.core import workbench
from apps.core.models import Audit, Case, Evidence
from apps.core.presentation import readable, role_name, workspace_name
from apps.core.services import add_evidence
from apps.identity.models import Grant
from apps.workflows.models import FactoryWork, HumanTask
from tests.helpers import rev, setup_case


API = '/api/v1'
PROJECTS = API + '/projects'
QUEUES = API + '/work/source-queues'


class StudioLayoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case(username='layout-reviewer')
        cls.project = f'/projects/{cls.case.pk}'
        cls.detail = API + cls.project

    def setUp(self):
        self.client.force_login(self.actor)

    def read(self, path, **query):
        response = self.client.get(path, query)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertIn('no-store', response['Cache-Control'])
        return response.json()

    def test_session_and_staff_navigation_use_current_next_destinations(self):
        self.assertEqual(Client().get(API + '/me').status_code, 401)
        session = self.read(API + '/session')
        self.assertTrue(session['signed_in'])
        shell = self.read(API + '/me')
        self.assertEqual(shell['work_desk_url'], '/my-work')
        self.assertEqual(session['next_url'], shell['work_desk_url'])
        links = {row['key']: row for row in shell['destinations'] if row['available']}
        for key, path in [('my_work', '/my-work'), ('overview', '/overview'), ('projects', '/projects'),
                          ('assistant', '/assistant'), ('setup', '/setup')]:
            self.assertEqual(links[key]['url'], path)
            self.assertEqual(links[key]['django_url'], path)
        self.assertEqual(role_name('PMO Lead'), 'Project management lead')
        self.assertEqual(readable('client_review.ready'), 'Client review · ready')

    def test_project_search_preserves_titles_as_json_data_and_omits_internal_badges(self):
        self.case.title = 'Client <script>alert(1)</script>'
        self.case.save(update_fields=['title'])
        response = self.client.get(PROJECTS, {'q': 'Client'})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertIn('no-store', response['Cache-Control'])
        row, = response.json()['items']
        self.assertEqual(row['title'], self.case.title)
        self.assertEqual(row['django_url'], self.project)
        self.assertEqual(row['case_id'], str(self.case.pk))
        for text in ('Synthetic demonstration', 'Revision ', 'UUID', 'Process coverage', 'Evidence to owned action'):
            self.assertNotContains(response, text)
        self.assertEqual(self.read(PROJECTS, q='missing-title')['items'], [])
        self.assertEqual(self.client.get(PROJECTS, {'status': 'invalid'}).status_code, 422)

    def test_friendly_sample_names_do_not_change_original_records_or_real_workspace_titles(self):
        original = 'Synthetic F01 duplicate decisions and corrected references'
        self.case.title = original
        self.case.save(update_fields=['title'])
        row, = self.read(PROJECTS, q='Transaction corrections')['items']
        self.assertEqual(row['title'], 'Transaction corrections')
        self.assertTrue(row['sample'])
        self.assertNotIn('Synthetic F01', str(row))
        self.case.refresh_from_db()
        self.assertEqual(self.case.title, original)
        self.case.synthetic = False
        self.case.save(update_fields=['synthetic'])
        self.assertEqual(workspace_name(self.case), original)
        row, = self.read(PROJECTS, q='Synthetic F01')['items']
        self.assertEqual(row['title'], original)
        self.assertFalse(row['sample'])
        self.assertEqual(workspace_name({'title': 'AF13 synthetic evidence and owner validation', 'synthetic': True}),
                         'Operational readiness')

    def test_project_tabs_and_setup_recheck_the_current_grants(self):
        grants = Grant.objects.filter(user=self.actor, case=self.case)
        grants.exclude(action__in=['case.read', 'meeting.read', 'finance.read', 'policy.read']).update(active=False)
        current = self.read(self.detail)
        tabs = {tab['key']: tab for tab in current['tabs']}
        self.assertEqual(set(tabs), {'journey', 'milestones', 'actions', 'money', 'month-end'})
        for key, tab in tabs.items():
            suffix = '' if key == 'journey' else '/' + key
            self.assertEqual(tab['api_url'], self.detail + suffix)
            self.assertEqual(tab['django_url'], '/finance/month-end' if key == 'month-end' else self.project + suffix)
        self.assertIsNotNone(current['facts']['finance'])
        self.assertEqual(self.read(tabs['money']['api_url'])['finance_url'], self.project + '/money')
        self.assertEqual(self.read(tabs['actions']['api_url'])['sections'][0]['key'], 'meetings')
        self.assertTrue(next(d['available'] for d in self.read(API + '/me')['destinations'] if d['key'] == 'setup'))

        grants.exclude(action='case.read').update(active=False)
        restricted = self.read(self.detail)
        self.assertEqual([tab['key'] for tab in restricted['tabs']], ['journey'])
        self.assertIsNone(restricted['facts']['finance'])
        for key in ('actions', 'money'):
            self.assertEqual(self.client.get(tabs[key]['api_url']).status_code, 404)
        self.assertFalse(next(d['available'] for d in self.read(API + '/me')['destinations'] if d['key'] == 'setup'))

    def test_document_records_are_exact_and_private_evidence_requires_csrf_and_current_revision(self):
        brief = 'Exact client brief <script>private()</script>'
        source = 'internal:layout-review'
        document = add_evidence(self.actor, self.case.pk, 'document', brief, source, rev(self.case))
        document.refresh_from_db()
        self.assertEqual((document.body, document.source), (brief, source))

        # The current staff UI records typed evidence. The generic document list exposes
        # metadata only, and private Finance proof must stay out of it altogether.
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.actor)
        token = client.get(API + '/session').json()['csrf_token']
        revision = client.get(self.detail).json()['revision']
        path = self.detail + '/incumbent-evidence'
        body = {'case_revision': revision, 'kind': 'ledger_resolution', 'value': 'Exact private source <script>x()</script>'}
        missing = client.post(path, body, content_type='application/json')
        self.assertEqual((missing.status_code, missing.json()['code']), (403, 'csrf_failed'))
        self.assertEqual(rev(self.case), revision)
        self.assertFalse(Evidence.objects.filter(case=self.case, kind=body['kind']).exists())
        saved = client.post(path, body, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(saved.status_code, 201, saved.content)
        proof = Evidence.objects.get(case=self.case, pk=saved.json()['id'])
        self.assertEqual((proof.kind, proof.body, proof.source),
                         (body['kind'], body['value'], 'supplied:private-ledger-api'))
        self.assertEqual(proof.created_by_id, self.actor.pk)
        self.assertEqual(rev(self.case), revision + 1)
        stale = client.post(path, body, content_type='application/json', HTTP_X_CSRFTOKEN=token)
        self.assertEqual((stale.status_code, stale.json()['code']), (409, 'stale_version'))
        self.assertEqual(Evidence.objects.filter(case=self.case, kind=body['kind']).count(), 1)
        documents = self.read(self.detail + '/documents')
        item, = documents['sections'][0]['items']
        self.assertEqual((item['record_id'], item['title']), (document.pk, 'Document'))
        self.assertNotIn('<script>', str(documents))
        self.assertNotIn(proof.source, str(documents))

    def test_browsing_does_not_create_business_records_or_expose_revoked_workspace(self):
        def counts():
            return {model: model.objects.count() for model in (Case, Evidence, Audit, Grant, FactoryWork, HumanTask)}

        before = counts()
        for path in (API + '/me', API + '/overview', API + '/work', PROJECTS, self.detail,
                     self.detail + '/documents', QUEUES):
            with self.subTest(path=path):
                self.read(path)
        self.assertEqual(counts(), before)
        Grant.objects.filter(user=self.actor, case=self.case, action='case.read').update(active=False)
        for path in (self.detail, self.detail + '/documents', self.detail + '/money'):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.read(PROJECTS)['items'], [])
        self.assertEqual(self.read(QUEUES)['items'], [])

    def test_finance_navigation_filters_before_pagination_and_rechecks_current_access(self):
        other = Case.objects.create(title='Restricted account', tenant=self.case.tenant, kind='project', synthetic=True)
        Grant.objects.create(user=self.actor, case=other, action='case.read')

        def sources():
            result = {}
            for row in self.read(QUEUES)['items']:
                for source in row['sources']:
                    self.assertEqual(source['url'], f"{PROJECTS}/{row['case_id']}/{source['key']}")
                result[row['case_id']] = {item['key'] for item in row['sources']}
            return result

        current = sources()
        self.assertIn('accounting-intake', current[str(self.case.pk)])
        self.assertNotIn(str(other.pk), current)
        self.assertEqual(self.client.get(f'{PROJECTS}/{other.pk}/money').status_code, 404)
        first = workbench.discover(self.actor, area='finance', page_size=1)
        self.assertEqual(first['cases'], [self.case])
        self.assertIsNone(first['next_cursor'])

        Grant.objects.create(user=self.actor, case=other, action='finance.read')
        self.assertEqual(sources()[str(other.pk)], {'accounting-intake'})
        self.assertEqual(self.read(f'{PROJECTS}/{other.pk}/money')['finance_url'], f'/projects/{other.pk}/money')
        cursor = workbench.discover(self.actor, area='finance', page_size=1)['next_cursor']
        self.assertIsNotNone(cursor)
        with self.assertRaises(ValidationError):
            workbench.discover(self.actor, page_size=1, cursor=cursor)
        with self.assertRaises(ValidationError):
            workbench.discover(self.actor, area='invalid')

        Grant.objects.filter(user=self.actor, case=self.case, action='finance.read').update(active=False)
        self.assertEqual(workbench.discover(self.actor, area='finance')['cases'], [other])
        self.assertEqual(self.client.get(self.detail + '/money').status_code, 404)
        # Separate BU and payroll grants do not allow access to invoicing or ledger queues.
        self.assertEqual(sources()[str(self.case.pk)], {'business-unit-intake', 'payroll/requests'})
        Grant.objects.filter(user=self.actor, case=self.case, action__in=['bu.read', 'payroll.read']).update(active=False)
        self.assertNotIn(str(self.case.pk), sources())
