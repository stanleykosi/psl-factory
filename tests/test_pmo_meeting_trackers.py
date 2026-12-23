import json
from datetime import timedelta
from unittest.mock import patch
from urllib.error import HTTPError

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, SimpleTestCase
from django.utils import timezone

from adapters import pmo_trackers
from apps.core.models import Case
from apps.pmo import jira_projects
from apps.pmo.activity_feeds import ActivitySnapshot, ProjectActivityFeed, record, review_sources
from tests.helpers import setup_case


def issue(ref, owner='Engineer', category='indeterminate'):
    return {'key': ref, 'fields': {'project': {'id': '101'}, 'summary': 'Repair the test dashboard',
            'status': {'name': 'In progress', 'statusCategory': {'key': category}},
            'assignee': {'accountId': 'account1', 'displayName': owner} if owner else None,
            'issuetype': {'name': 'Bug'}, 'priority': {'name':'High'}, 'security': None,
            'updated': '2026-12-03T09:00:00.000+0100', 'duedate': None}}


class TrackerReaderTests(SimpleTestCase):
    def test_connection_uses_remaining_time_after_opener_setup(self):
        from io import BytesIO
        with patch.dict('os.environ', PSL_PMO_FEED_AUTH_EXAMPLE='Bearer example'), patch.object(
                pmo_trackers, 'build_opener') as opener, patch.object(
                pmo_trackers, 'monotonic', side_effect=[1, 3, 3, 3, 3, 3]):
            opener.return_value.open.return_value = BytesIO(b'{}')
            pmo_trackers.read_json('https://example.test', 'PSL_PMO_FEED_AUTH_EXAMPLE', timeout=3)
            self.assertEqual(opener.return_value.open.call_args.kwargs['timeout'], 1)

    def test_jira_total_bytes_and_slow_reader(self):
        from io import BytesIO
        from types import SimpleNamespace
        config = {'site':'example','project_id':'101','auth_env':'PSL_PMO_FEED_AUTH_EXAMPLE'}
        pages = iter([{'issues':[], 'nextPageToken':'x'}, {'issues':[], 'isLast':True}])
        with patch.object(pmo_trackers, 'MAX_JIRA_BYTES', 42), self.assertRaises(ValidationError):
            pmo_trackers.jira(config, lambda *args: next(pages))
        clock, timeouts = [0], []
        class Slow(BytesIO):
            fp = SimpleNamespace(raw=SimpleNamespace(_sock=SimpleNamespace(settimeout=timeouts.append)))

            def read1(self, size):
                clock[0] += 1
                return super().read1(1)

        with patch.dict('os.environ',PSL_PMO_FEED_AUTH_EXAMPLE='Bearer example'), patch.object(
                pmo_trackers,'build_opener') as opener, patch.object(pmo_trackers,'monotonic',side_effect=lambda:clock[0]):
            opener.return_value.open.return_value = Slow(b'{"valid":true}')
            with self.assertRaises(ValidationError):
                pmo_trackers.read_json('https://example.test',config['auth_env'],timeout=3)
        self.assertEqual(timeouts,[3,2,1])

    def test_project_and_issue_security_pagination(self):
        config = {'site':'psl-example', 'project_id':'101', 'auth_env':'PSL_PMO_FEED_AUTH_EXAMPLE'}
        hidden = issue('ENG-2')
        hidden['fields']['security'] = {'id':'private'}
        pages = iter([{'issues':[issue('ENG-1'), hidden], 'nextPageToken':'next', 'isLast':False},
                      {'issues':[issue('ENG-3',None,'done')], 'isLast':True}])
        rows = pmo_trackers.jira(config, lambda url,auth: next(pages))
        self.assertEqual([r['reference'] for r in rows], ['ENG-1', 'ENG-3'])
        self.assertIsNone(rows[1]['owner'])
        wrong = issue('OTHER-1')
        wrong['fields']['project']['id'] = '202'
        for page in [{'issues':[wrong], 'isLast':True}, {'issues':[], 'isLast':False}]:
            with self.assertRaises(ValidationError):
                pmo_trackers.jira(config, lambda url,auth: page)

    def test_jira_limits_unique_pages_hidden_rows_and_late_success(self):
        config = {'site': 'psl-example', 'project_id': '101', 'auth_env': 'PSL_PMO_FEED_AUTH_EXAMPLE'}
        pages = iter([{'issues': [], 'nextPageToken': str(i)} for i in range(2)])
        with patch.object(pmo_trackers, 'MAX_JIRA_PAGES', 2), self.assertRaises(ValidationError):
            pmo_trackers.jira(config, lambda url, auth: next(pages))
        hidden = issue('ENG-2')
        hidden['fields']['security'] = {'id': 'private'}
        pages = iter([{'issues': [hidden], 'nextPageToken': 'next'}, {'issues': [issue('ENG-1')], 'isLast': True}])
        with patch.object(pmo_trackers, 'MAX_JIRA_ROWS', 1), self.assertRaisesMessage(ValidationError, 'issue limit'):
            pmo_trackers.jira(config, lambda url, auth: next(pages))
        with patch.object(pmo_trackers, 'monotonic', side_effect=[0, 0, pmo_trackers.JIRA_TIMEOUT_SECONDS]), \
                self.assertRaisesMessage(ValidationError, 'time limit'):
            pmo_trackers.jira(config, lambda url, auth: {'issues': [], 'isLast': True})

    def test_jira_caps_transport_timeout_at_remaining_budget(self):
        config = {'site': 'psl-example', 'project_id': '101', 'auth_env': 'PSL_PMO_FEED_AUTH_EXAMPLE'}
        with patch.object(pmo_trackers, 'JIRA_TIMEOUT_SECONDS', 5), \
                patch.object(pmo_trackers, 'monotonic', side_effect=[0, 3, 4, 4]), \
                patch.object(pmo_trackers, 'read_json', return_value={'issues': [], 'isLast': True}) as read:
            self.assertEqual(pmo_trackers.jira(config), [])
            self.assertEqual(read.call_args.kwargs, {'timeout': 2})

    def test_workbook_scopes_rows_and_checks_headers(self):
        config = {'drive':'drive','item':'book','table':'issues','project_reference':'A','auth_env':'PSL_PMO_FEED_AUTH_EXAMPLE',
                  'columns':dict(project='Project', reference='ID', description='Issue', status='Status')}
        table = [['Project','ID','Issue','Status'], ['A','S1','Own issue','Open'],['B','S2','Other client','Closed']]
        result = pmo_trackers.workbook(config, lambda url, auth: {'values':table})
        self.assertEqual(result, [dict(reference='S1', description='Own issue', status='Open')])
        with self.assertRaises(ValidationError):
            pmo_trackers.workbook(config, lambda url,auth: {'values':[['Wrong']]})


class JiraProjectTests(TestCase):
    def setUp(self):
        self.actor, self.case = setup_case()
        self.actor.is_superuser = True
        self.actor.save(update_fields=['is_superuser'])
        self.client.force_login(self.actor)
        self.path = f'/api/v1/projects/{self.case.pk}/engineering'
        connection = {self.case.tenant:{'site':'psl-example','auth_env':'PSL_PMO_FEED_AUTH_EXAMPLE','synthetic':True}}
        self.enterContext(patch.dict('os.environ', {'PSL_JIRA_CONNECTIONS':json.dumps(connection)}))

    def post(self, body, path=None):
        return self.client.post(path or self.path, body, content_type='application/json')

    def link(self):
        remote = {'site':'psl-example','project_id':'101','key':'ENG','name':'Engineering'}
        with patch.object(pmo_trackers, 'jira_project', return_value=remote):
            res = self.post({'action':'link','project':'ENG','revision':self.case.revision})
        self.assertEqual(res.status_code, 200, res.content)
        return ProjectActivityFeed.objects.get(case=self.case)

    def test_normal_api_worker_summary_recovery_and_unlink(self):
        feed = self.link()
        open_issue = issue('ENG-1')
        open_issue['fields']['duedate'] = '2000-01-01'
        page = {'issues':[open_issue, issue('ENG-2',None,'done')], 'isLast':True}
        with patch.object(pmo_trackers, 'read_json', return_value=page):
            call_command('sync_pmo_trackers','--force')
            call_command('sync_pmo_trackers','--force')
        self.assertEqual(ActivitySnapshot.objects.count(),1)
        detail = self.client.get(self.path).json()
        self.assertEqual((detail['total'], detail['in_progress'], detail['done']), (2,1,1))
        self.assertEqual(detail['attention']['overdue'],1)
        self.assertEqual(detail['attention']['unassigned_open'],0)
        self.assertEqual(detail['attention']['by_type'],[{'name':'Bug','count':2}])
        self.assertEqual(self.client.get(self.path, {'q':'ENG-1'}).json()['matching'],1)
        summary = jira_projects.assistant_sources(self.actor, Case.objects.filter(pk=self.case.pk), 'Engineer')
        self.assertIn('2 visible issues', summary[0]['fact'])
        self.assertIn('ENG-1', str(summary))
        with patch.object(pmo_trackers, 'read_json', side_effect=TimeoutError()):
            call_command('sync_pmo_trackers','--force')
        held = self.client.get(self.path).json()
        self.assertEqual(held['links'][0]['state'],'unavailable')
        self.assertEqual(held['total'],2)
        record(feed.pk, timezone.now()-timedelta(hours=1), [])
        self.assertEqual(ActivitySnapshot.objects.count(), 1)
        with patch.object(pmo_trackers, 'read_json', side_effect=HTTPError('',403,'restricted',{},None)):
            call_command('sync_pmo_trackers','--force')
        self.assertIsNone(self.client.get(self.path).json()['total'])
        result = self.post({'action':'unlink','link_id':feed.pk,'revision':detail['revision']})
        self.assertEqual(result.json()['links'], [])
        self.assertEqual(review_sources(self.actor,self.case),[])
        self.assertEqual(ActivitySnapshot.objects.count(),1)

    def test_real_lead_can_link_and_project_member_can_read(self):
        from tests.helpers import admit_department
        lead, member = admit_department(self.actor, self.case, 'pmo-lead', member=True)
        self.case.refresh_from_db()
        self.client.force_login(lead)
        self.link()
        self.assertTrue(self.client.get(self.path).json()['can_link'])
        self.client.force_login(member)
        result = self.client.get(self.path)
        self.assertEqual(result.status_code,200,result.content)
        self.assertFalse(result.json()['can_link'])

    def test_role_scope_and_single_project_owner(self):
        self.link()
        member, other = setup_case(username='another-pm')
        remote = {'site':'psl-example','project_id':'101','key':'ENG','name':'Engineering'}
        with patch.object(pmo_trackers, 'jira_project', return_value=remote):
            result = self.post({'action':'link','project':'ENG','revision':other.revision},
                               f'/api/v1/projects/{other.pk}/engineering')
        self.assertNotEqual(result.status_code,200)
        self.client.force_login(member)
        self.assertIn(self.client.get(self.path).status_code,(403,404))
        result = self.post({'action':'link','project':'ENG','revision':other.revision},
                           f'/api/v1/projects/{other.pk}/engineering')
        self.assertEqual(result.status_code,403)
