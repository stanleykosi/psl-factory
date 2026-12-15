from hashlib import sha256
import os
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.agents.models import AgentJob, CaseUpload
from apps.agents.upload_jobs import ROLES
from apps.documents.controlled import register_template
from apps.identity.models import Grant
from tests.document_helpers import DEFINITION
from tests.factory_helpers import fixture
from tests.helpers import rev


class DesignConsolidationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sample = fixture(username='screen-operator')
        private = fixture(username='private-screen-operator')
        cls.actor, cls.case, cls.work = sample['actor'], sample['case'], sample['work']
        cls.template_owner = sample['evidence']['policy_decision']
        cls.other = private['case']
        cls.project = f'/api/v1/projects/{cls.case.pk}'
        cls.other_project = f'/api/v1/projects/{cls.other.pk}'
        cls.files = f'/api/v1/cases/{cls.case.pk}'
        cls.upload = CaseUpload.objects.create(
            case=cls.case, actor=cls.actor, name='permitted.txt', key='permitted', sha256=sha256(b'proof').hexdigest(), size=5,
        )
        cls.job = AgentJob.objects.create(upload=cls.upload, actor=cls.actor, role='A01', status='draft',
                                          result={'summary': 'Private draft body'})

    def get_json(self, path, params=None, *, status=200):
        response = self.client.get(path, params)
        self.assertEqual(response.status_code, status, response.content[:300])
        self.assertIn('no-store', response.headers['Cache-Control'])
        return response.json()

    def post_json(self, path, body, *, status=200):
        response = self.client.post(path, body, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content[:300])
        return response.json()

    def test_sign_in_and_factory_navigation_use_native_session(self):
        overview = '/api/v1/overview'
        self.assertEqual(self.get_json(overview, status=401)['code'], 'unauthenticated')
        before = self.get_json('/api/v1/session')
        self.assertFalse(before['signed_in'])
        self.assertEqual(before['next_url'], '/sign-in')
        session = self.post_json('/api/v1/session', {
            'username': self.actor.username, 'password': 'test-only-password', 'next_url': '/overview',
        })
        self.assertTrue(session['signed_in'])
        self.assertEqual(session['next_url'], '/overview')
        destinations = self.get_json('/api/v1/me')['destinations']
        self.assertIn('/overview', [row['url'] for row in destinations if row['available']])
        data = self.get_json(overview)
        self.assertTrue(data['as_of'])
        self.assertEqual(data['lines'], [{'key': self.work.definition, 'title': 'Invoice preparation and delivery',
                                         'total': 1}])
        queue = self.get_json('/api/v1/work', {'queue': 'active', 'line': self.work.definition})
        self.assertEqual([row['id'] for row in queue['items']], [self.work.pk])

    def test_sign_in_can_switch_to_exact_scoped_destination_with_work_email(self):
        user = get_user_model().objects.create_user('sample-other-session', email='preparer@example.invalid',
                                                     password='synthetic-other-session-only')
        Grant.objects.create(case=self.case, user=user, action='case.read')
        self.client.force_login(self.actor)
        target = f'/projects/{self.case.pk}'
        entry = self.get_json('/api/v1/session')
        self.assertTrue(entry['signed_in'])
        self.assertNotIn(self.case.title, str(entry))
        result = self.post_json('/api/v1/session', {'username': 'PREPARER@example.invalid',
                                'password': 'synthetic-other-session-only', 'next_url': target})
        self.assertEqual(result['next_url'], target)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        page = self.get_json(self.project)
        self.assertEqual(page['case_id'], str(self.case.pk))
        self.assertEqual(page['items'], [])
        self.assertIsNone(page['facts']['finance'])
        self.assertEqual(self.get_json(self.other_project, status=404)['code'], 'not_found')

        kept = self.post_json('/api/v1/session', {'username': user.username, 'password': 'synthetic-other-session-only',
                                                 'next_url': target, 'remember': True})
        self.assertEqual(kept['next_url'], target)
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_sign_in_rejects_ambiguous_email_and_unsafe_destination(self):
        users = get_user_model().objects
        for name in ('sample-email-first', 'sample-email-second'):
            users.create_user(name, email='shared@example.invalid', password='synthetic-shared-email-only')
        bad = self.post_json('/api/v1/session', {'username': 'shared@example.invalid',
                             'password': 'synthetic-shared-email-only'}, status=422)
        self.assertEqual(bad['code'], 'sign_in_failed')
        self.assertFalse(self.client.session.get('_auth_user_id'))
        good = self.post_json('/api/v1/session', {'username': 'sample-email-first',
                              'password': 'synthetic-shared-email-only', 'next_url': 'https://example.invalid/private/'})
        self.assertTrue(good['signed_in'])
        self.assertEqual(good['next_url'], '/my-work')
        self.assertEqual(self.get_json('/api/v1/me/account')['username'], 'sample-email-first')

    def test_project_links_are_limited_by_case_and_action(self):
        self.client.force_login(self.actor)
        page = self.get_json(self.project)
        tabs = {tab['key']: tab['api_url'] for tab in page['tabs']}
        self.assertEqual(tabs['money'], self.project + '/money')
        registers = self.get_json(tabs['registers'])
        self.assertIn(self.project + '/issues', [section['api_url'] for section in registers['sections']])
        linked = next(row for row in page['items'] if row['id'] == self.work.pk)
        self.assertEqual(linked['django_url'], f'/work/{self.work.pk}')
        self.assertEqual(self.get_json(linked['api_url'])['id'], self.work.pk)
        self.assertEqual(self.get_json(self.other_project, status=404)['code'], 'not_found')
        Grant.objects.filter(case=self.case, user=self.actor, action__in=['issue.read', 'finance.read']).update(active=False)
        remaining = self.get_json(self.project)
        self.assertNotIn('money', [tab['key'] for tab in remaining['tabs']])
        self.assertNotIn(self.work.pk, [row['id'] for row in remaining['items']])
        self.assertNotIn('issues', [section['key'] for section in self.get_json(tabs['registers'])['sections']])
        self.assertEqual(self.get_json(linked['api_url'], status=404)['code'], 'not_found')

    def test_project_journey_orders_work_and_limits_finance_and_assistant_to_current_scope(self):
        from apps.agents.assistant_models import AssistantConversation
        from apps.core.services import add_evidence
        from apps.workflows import factory_minutes
        from tests.meeting_helpers import MINUTES_DEFINITION

        self.client.force_login(self.actor)
        notes = add_evidence(self.actor, self.case.pk, 'meeting_notes', 'Sample chronology source', 'synthetic:journey')
        template = register_template(self.actor, self.case.pk, 'Journey minutes', MINUTES_DEFINITION,
                                     self.template_owner.pk, rev(self.case))
        selection = {'protocol': factory_minutes.PROTOCOL, 'evidence_id': notes.pk, 'template_id': template.pk,
                     'meeting_version_id': None, 'audience': 'internal', 'publish': False}
        ordered = [self.work.pk]
        for index in range(22):
            work = factory_minutes.start(self.actor, self.case.pk, f'sample-journey-{index}', f'SAMPLE-JOURNEY-{index:02}',
                                         selection, rev(self.case))
            ordered.append(work.pk)
        page = self.get_json(self.project)
        self.assertEqual([row['id'] for row in page['items']], ordered[:20])
        self.assertEqual(page['facts']['total'], 23)
        self.assertEqual(page['facts']['waiting'], int(self.work.status in ('waiting', 'waiting_effect')))
        finance = page['facts']['finance']
        self.assertTrue(finance['can_read_invoices'])
        self.assertEqual((finance['stages'], finance['delivered']), (1, 0))
        self.assertEqual(page['next_page'], 2)
        continuation = self.get_json(self.project, {'page': page['next_page']})
        self.assertEqual([row['id'] for row in continuation['items']], ordered[20:])
        self.assertEqual(continuation['items'][-1]['reference'], 'SAMPLE-JOURNEY-21')
        self.assertIsNone(continuation['next_page'])

        launch = next(row for row in page['assistant'] if row['agent'] == 'tola')
        self.assertEqual(launch['scope'], 'project')
        self.assertFalse(AssistantConversation.objects.exists())
        body = {'agent': launch['agent'], 'scope': launch['scope'], 'idempotency_key': str(uuid4())}
        denied = self.post_json(launch['api_url'], {**body, 'case_id': str(self.other.pk)}, status=404)
        self.assertEqual(denied['code'], 'not_found')
        self.assertFalse(AssistantConversation.objects.exists())
        chat = self.post_json(launch['api_url'], {**body, 'case_id': page['case_id']})
        self.assertEqual((chat['case_id'], chat['scope'], chat['agent']), (str(self.case.pk), 'project', 'tola'))
        self.assertEqual(AssistantConversation.objects.get(pk=chat['conversation_id']).actor_id, self.actor.pk)

        Grant.objects.filter(case=self.case, user=self.actor, action__in=['finance.read', 'agent.extract']).update(active=False)
        limited = self.get_json(self.project)
        self.assertFalse(limited['facts']['finance']['can_read_invoices'])
        self.assertIsNone(limited['facts']['finance']['delivered'])
        self.assertEqual(limited['assistant'], [])
        self.assertEqual(limited['facts']['total'], 22)
        self.assertNotIn(self.work.pk, [row['id'] for row in limited['items']])
        self.assertEqual(self.get_json(f"{launch['api_url']}/{chat['conversation_id']}", status=404)['code'], 'not_found')

    def test_leadership_reader_is_available_to_scoped_access_configuration(self):
        from apps.identity.actions import ACTIONS

        self.assertIn('report.read', ACTIONS)
        self.client.force_login(self.actor)
        path = self.project + '/leadership-report-intake'
        query = {'kind': 'monthly_executive', 'domain': 'meetings'}
        options = self.get_json(path, query)
        self.assertEqual(options['revision'], rev(self.case))
        self.assertEqual(options['source_domain'], 'meetings')
        self.assertIn(self.template_owner.pk, [proof['id'] for proof in options['owner_evidence']])
        self.assertEqual(self.get_json(path, {'kind': 'unknown'}, status=422)['code'], 'action_unavailable')
        Grant.objects.filter(case=self.case, user=self.actor, action='report.read').update(active=False)
        self.assertEqual(self.get_json(path, query, status=404)['code'], 'not_found')

    def test_onboarding_and_password_use_same_shell_and_do_not_grant_access(self):
        old = 'synthetic-new-account'
        user = get_user_model().objects.create_user('new-operator', password=old)
        self.assertTrue(self.post_json('/api/v1/session', {'username': user.username, 'password': old})['signed_in'])
        onboarding = '/api/v1/me/onboarding'
        self.assertEqual(self.get_json(onboarding), {'admitted': False, 'can_create_workspace': False,
                                                    'next_url': '/sign-in'})
        self.assertFalse(Grant.objects.filter(user=user).exists())
        password = f'Sample!Account-{uuid4()}'
        result = self.post_json('/api/v1/me/account/password', {
            'old_password': old, 'new_password1': password, 'new_password2': password,
        })
        self.assertTrue(result['signed_in'])
        self.assertEqual(self.get_json('/api/v1/me/account')['username'], user.username)
        user.refresh_from_db()
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.check_password(old))
        self.assertFalse(Grant.objects.filter(user=user).exists())
        self.assertEqual(self.get_json(self.project, status=404)['code'], 'not_found')
        Grant.objects.create(case=self.case, user=user, action='case.read')
        self.assertEqual(self.get_json(onboarding), {'admitted': True, 'can_create_workspace': False,
                                                    'next_url': '/my-work'})
        self.assertEqual(self.get_json(self.project)['case_id'], str(self.case.pk))

    def test_project_tabs_use_current_grants_and_native_milestone(self):
        self.client.force_login(self.actor)
        Grant.objects.get_or_create(case=self.case, user=self.actor, action='milestone.complete')
        tabs = {row['key']: row['api_url'] for row in self.get_json(self.project)['tabs']}
        milestones = self.get_json(tabs['milestones'])
        completion = next(row for section in milestones['sections'] for row in section['items']
                          if row['title'] == 'Contract completion criterion')
        self.assertEqual(completion['state_code'], 'recorded')
        proof = self.get_json(completion['api_url'])
        self.assertEqual((proof['id'], proof['name']), (completion['record_id'], completion['title']))
        money = self.get_json(tabs['money'])
        stage = next(row for row in money['items'] if row['key'] == 'completion')
        self.assertEqual(stage['milestone_id'], proof['id'])
        self.assertEqual((stage['currency'], stage['amount']), ('NGN', '42.00'))
        self.assertEqual(self.get_json(self.other_project + '/milestones', status=404)['code'], 'not_found')
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        self.assertEqual(self.get_json(tabs['money'], status=404)['code'], 'not_found')
        self.assertEqual(self.get_json(completion['api_url']), proof)

    def test_exact_project_action_uses_native_ownership_deadline_and_revision(self):
        from django.utils import timezone
        from apps.pmo.meetings import create_action

        self.client.force_login(self.actor)
        item = create_action(self.actor, self.case.pk, 'SCREEN-ACTION', 'Check the approval evidence', self.actor.pk,
                             None, self.template_owner.pk, 'Synthetic action', rev(self.case))
        actions = self.project + '/actions'
        listing = self.get_json(actions)
        selected = next(row for section in listing['sections'] for row in section['items'] if row['record_id'] == item.pk)
        url = selected['api_url']
        self.assertEqual(url, f'{actions}/{item.pk}')
        due = timezone.localtime().replace(second=0, microsecond=0)
        values = {'operation': 'assign', 'owner': self.actor.pk, 'due_at': due.isoformat(),
                  'evidence': self.template_owner.pk, 'reason': 'Deadline recorded', 'revision': rev(self.case),
                  'action_revision': 1}
        assigned = self.post_json(url, values)
        item.refresh_from_db()
        self.assertEqual(item.current.due_at, due)
        self.assertEqual(assigned['current']['owner']['id'], self.actor.pk)
        self.assertEqual(assigned['current']['revision'], 2)
        stale = self.post_json(url, {**values, 'revision': assigned['revision']}, status=409)
        self.assertEqual(stale['code'], 'stale_version')
        self.post_json(url, {'operation': 'complete', 'revision': assigned['revision'], 'action_revision': 2,
                             'evidence': self.template_owner.pk, 'reason': 'Approval evidence checked'})
        self.assertEqual(self.get_json(url)['current']['status'], 'completed')
        completed = self.get_json(actions, {'state': 'completed', 'owner': self.actor.pk})
        self.assertEqual([row['title'] for group in completed['sections'] for row in group['items']],
                         ['Check the approval evidence'])
        unassigned = self.get_json(actions, {'owner': 'unassigned'})
        self.assertFalse(any(section['items'] for section in unassigned['sections']))
        invalid = self.get_json(actions, {'owner': '999999999999'}, status=422)
        self.assertEqual(invalid['code'], 'invalid_filter')
        self.assertEqual(self.get_json(f'{self.other_project}/actions/{item.pk}', status=404)['code'], 'not_found')

    def test_api_project_action_assignment_completion_and_history(self):
        from django.utils import timezone
        from apps.pmo.meetings import create_action

        self.client.force_login(self.actor)
        item = create_action(self.actor, self.case.pk, 'API-SCREEN-ACTION', 'Check sample evidence', self.actor.pk,
                             None, self.template_owner.pk, 'Synthetic action', rev(self.case))
        url = f'/api/v1/projects/{self.case.pk}/actions/{item.pk}'
        options = self.client.get(url).json()
        self.assertIn('assign', options['operations'])
        due = timezone.now().replace(microsecond=0).isoformat()
        body = {'operation': 'assign', 'owner': self.actor.pk, 'due_at': due, 'evidence': self.template_owner.pk,
                'reason': 'Sample deadline', 'revision': options['revision'], 'action_revision': options['current']['revision']}
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        assigned = response.json()
        self.assertEqual(assigned['current']['deadline'], due.replace('+00:00', 'Z'))
        self.assertEqual(self.client.post(url, body, content_type='application/json').status_code, 409)
        completed = self.client.post(url, {
            'operation': 'complete', 'evidence': self.template_owner.pk, 'reason': 'Verified the exact evidence',
            'revision': assigned['revision'], 'action_revision': assigned['current']['revision'],
        }, content_type='application/json')
        self.assertEqual(completed.json()['current']['status'], 'completed')
        self.assertEqual([state['revision'] for state in self.client.get(url).json()['history']], [3, 2, 1])
        Grant.objects.filter(case=self.case, user=self.actor, action='meeting.read').update(active=False)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_project_action_reassignment_preserves_progress_and_rejects_another_stale_owner(self):
        from datetime import timedelta
        from django.db import connection
        from django.utils import timezone
        from apps.pmo.meetings import change_action, create_action

        self.assertEqual(connection.vendor, 'postgresql')
        users = get_user_model().objects
        successor = users.create_user('next-project-action-owner')
        alternative = users.create_user('other-project-action-owner')
        Grant.objects.bulk_create([
            Grant(case=self.case, user=user, action=action)
            for user in (successor, alternative)
            for action in ('case.read', 'meeting.read', 'action.own', 'action.work')
        ])
        due = timezone.now() + timedelta(days=1, seconds=23)
        item = create_action(self.actor, self.case.pk, 'SCREEN-OWNER-CHANGE', 'Check the sample handover',
                             self.actor.pk, due, self.template_owner.pk, 'Fictional commitment', rev(self.case))
        started = change_action(self.actor, self.case.pk, item.pk, 'start', self.template_owner.pk,
                                'Started the fictional commitment', rev(self.case), 1)
        url = f'{self.project}/actions/{item.pk}'
        self.client.force_login(self.actor)
        options = self.get_json(url)
        self.assertIn('reassign', options['operations'])
        self.assertEqual(options['current']['owner']['id'], self.actor.pk)
        self.assertTrue({successor.pk, alternative.pk} <= {row['id'] for row in options['owners']})
        command = {'operation': 'reassign', 'owner': successor.pk, 'evidence': self.template_owner.pk,
                   'reason': 'Current sample owner takes over the action', 'revision': rev(self.case),
                   'action_revision': started.number}
        # The combined owner picker is also used for Assign. Reassign refuses the existing owner.
        invalid = self.post_json(url, {**command, 'owner': self.actor.pk}, status=422)
        self.assertEqual(invalid['code'], 'invalid_input')
        self.assertIn('owner', [field['name'] for field in invalid['fields']])
        self.assertEqual(item.states.count(), 2)
        updated = self.post_json(url, {**command, 'due_at': (due + timedelta(days=1)).isoformat()})
        self.assertEqual(updated['current']['deadline'], options['current']['deadline'])
        item.refresh_from_db()
        assigned = item.current
        self.assertEqual((assigned.owner_id, assigned.status, assigned.due_at, assigned.due_basis),
                         (successor.pk, 'in_progress', due, started.due_basis))
        self.assertEqual(assigned.reason, command['reason'])
        self.assertEqual(list(item.states.order_by('number').values_list('number', 'owner_id', 'status', 'due_at')), [
            (1, self.actor.pk, 'open', due), (2, self.actor.pk, 'in_progress', due),
            (3, successor.pk, 'in_progress', due),
        ])
        page = self.get_json(url)
        self.assertNotIn('complete', page['operations'])
        self.assertEqual([row['owner']['id'] for row in page['history']], [successor.pk, self.actor.pk, self.actor.pk])

        stale = {**command, 'owner': alternative.pk, 'revision': rev(self.case),
                 'reason': 'A stale second assignment must not replace the current owner'}
        self.assertEqual(self.post_json(url, stale, status=409)['code'], 'stale_version')
        item.refresh_from_db()
        self.assertEqual(item.current_id, assigned.pk)
        self.assertEqual(item.states.count(), 3)

        self.client.force_login(successor)
        page = self.get_json(url)
        self.assertNotIn('reassign', page['operations'])
        self.assertIn('complete', page['operations'])
        denied = self.post_json(url, {**stale, 'action_revision': assigned.number}, status=403)
        self.assertEqual(denied['code'], 'forbidden')
        item.refresh_from_db()
        self.assertEqual(item.current_id, assigned.pk)
        self.assertEqual(item.states.count(), 3)

    def test_department_assistant_entry_keeps_file_reviews_on_their_project(self):
        from apps.agents.file_draft_reviews import draft_digest

        self.client.force_login(self.actor)
        sourced = AgentJob.objects.create(
            upload=self.upload, actor=self.actor, role='A02', status='draft',
            result={'summary': 'Private sourced draft', 'quotes': ['proof'], 'gaps': [],
                    'source_sha256': self.upload.sha256, 'model': 'synthetic'},
        )
        agents = self.get_json('/api/v1/me')['assistant_agents']
        self.assertIn('tola', agents)
        self.assertTrue(set(agents).isdisjoint(ROLES))
        assistant = '/api/v1/assistant/conversations'
        self.assertEqual(self.get_json(assistant)['items'], [])
        files = self.get_json(self.files + '/files')
        self.assertEqual([file['name'] for file in files['items']], [self.upload.name])
        self.assertEqual({agent['key'] for agent in files['agents']}, set(ROLES))
        jobs = {job['job_id']: job for job in files['jobs']}
        self.assertEqual(jobs[sourced.pk]['draft']['summary'], 'Private sourced draft')
        self.assertEqual(jobs[sourced.pk]['draft']['excerpts'], ['proof'])
        self.assertIsNone(jobs[self.job.pk]['draft'])
        self.assertTrue(jobs[self.job.pk]['recovery_pin'])
        incomplete = f'{self.files}/file-drafts/{self.job.pk}'
        refusal = self.post_json(incomplete + '/review', {
            'draft': draft_digest(self.job), 'summary': self.job.result['summary'], 'gaps': [],
            'note': 'An unsupported summary cannot be retained.',
        }, status=422)
        self.assertIn('source excerpts', refusal['message'])
        self.assertIsNone(self.get_json(incomplete)['reviewed_evidence_id'])

        Grant.objects.filter(case=self.case, user=self.actor, action='agent.extract').update(active=False)
        self.assertEqual(self.get_json(assistant)['items'], [])
        restricted = self.get_json(self.files + '/files')
        self.assertEqual(restricted['jobs'], [])
        self.assertEqual(restricted['agents'], [])
        self.assertEqual(self.get_json(f'{self.files}/file-drafts/{sourced.pk}', status=404)['code'], 'not_found')

    def test_template_catalog_reads_controlled_versions_and_revokes_access(self):
        self.client.force_login(self.actor)
        Grant.objects.get_or_create(case=self.case, user=self.actor, action='document.template')
        Grant.objects.get_or_create(case=self.case, user=self.actor, action='document.read')
        title = 'Controlled weekly layout'
        versions = [register_template(self.actor, self.case.pk, title, DEFINITION,
                                      self.template_owner.pk, rev(self.case)) for _ in range(2)]
        url = next(tab['api_url'] for tab in self.get_json(self.project)['tabs'] if tab['key'] == 'templates')
        catalogue = self.get_json(url)
        rows = [(row['id'], row['version']) for row in catalogue['items'] if row['name'] == title]
        self.assertEqual(rows, [(versions[1].pk, 2), (versions[0].pk, 1)])
        self.assertTrue(catalogue['can_upload'])
        self.assertIn(self.template_owner.pk, [proof['id'] for proof in catalogue['proofs']])
        invalid = self.get_json(url, {'templates': 'invalid'}, status=422)
        self.assertIn('invalid', invalid['message'])
        Grant.objects.filter(case=self.case, user=self.actor, action='document.read').update(active=False)
        self.assertNotIn('templates', [tab['key'] for tab in self.get_json(self.project)['tabs']])
        self.assertEqual(self.get_json(url, status=403)['code'], 'forbidden')

    @patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
    def test_department_chat_does_not_offer_a_manual_specialist_dispatch(self):
        from apps.agents.assistant_models import AssistantConversation

        self.client.force_login(self.actor)
        assistant = '/api/v1/assistant/conversations'
        source = b'Synthetic acceptance evidence.\n'
        with patch('adapters.case_uploads.put') as store:
            for role in ROLES:
                with self.subTest(role=role):
                    response = self.client.post(assistant, {'workspace': self.case.pk, 'role': role,
                                                           'file': SimpleUploadedFile('source.txt', source)})
                    self.assertEqual(response.status_code, 415)
                    self.assertEqual(response.json()['code'], 'unsupported_media_type')
                    refusal = self.post_json(assistant, {'case_id': str(self.case.pk), 'agent': role,
                                             'idempotency_key': str(uuid4())}, status=422)
                    self.assertEqual(refusal['code'], 'invalid_input')
                    self.assertIn('agent', [field['name'] for field in refusal['fields']])
            store.assert_not_called()
        self.assertFalse(AssistantConversation.objects.exists())
        self.assertFalse(CaseUpload.objects.filter(name='source.txt').exists())
        self.assertFalse(AgentJob.objects.filter(upload__name='source.txt').exists())
