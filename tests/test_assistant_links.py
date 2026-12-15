"""Assistant deep links and evidence readback after retirements of server-rendered screens."""
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase
from django.urls import reverse

from apps.agents import assistant
from apps.agents.assistant_links import record_href
from apps.agents.assistant_models import AssistantConversation
from apps.identity.models import Grant
from apps.pmo import bid_sharing
from apps.pmo.models import RFPCase
from tests.helpers import setup_case
from tests.test_rfp import fixture as bid_fixture


BASE = '/api/v1/assistant'


class AssistantLinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case = setup_case(username='assistant-links')
        cls.other, cls.another = setup_case(username='other-assistant-links')

    def post(self, path, body, status=200):
        response = self.client.post(path, body, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def open(self):
        self.client.force_login(self.actor)
        opened = self.post(BASE + '/conversations', {
            'case_id': str(self.case.pk), 'agent': 'tola', 'idempotency_key': str(uuid4()),
        })
        self.assertEqual(opened['django_url'], '/assistant/' + opened['conversation_id'])
        return BASE + '/conversations/' + opened['conversation_id']

    @patch.dict('os.environ', OPENROUTER_MODEL='synthetic', OPENROUTER_API_KEY='synthetic')
    def test_exact_authorised_transfer_becomes_a_link_and_disappears_when_access_changes(self):
        path = self.open()
        sources = self.client.get(path).json()['available_sources']
        project = next(row for row in sources if row['label'] == 'Workspace')
        self.assertEqual(project['django_url'], f'/projects/{self.case.pk}')
        key = str(uuid4())
        self.post(path + '/messages', {
            'text': 'Pass my question about this project to Finance.',
            'source_keys': [project['key']], 'idempotency_key': key,
        }, status=202)
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Chidi can check this project.', 'citations': ['S1'], 'next_work': 'assistant:chidi',
        }):
            self.assertTrue(assistant.worker_once())
        read = BASE + '/turns/' + key
        message = self.client.get(read).json()
        self.assertEqual(message['sources'], [{'label': 'Workspace', 'django_url': project['django_url']}])
        self.assertEqual(message['transfer_url'], read + '/transfer')
        self.assertEqual(message['transfer_agent'], 'chidi')
        self.assertIsNone(message['draft_url'])
        self.assertEqual(self.client.get(message['transfer_url']).status_code, 405)
        self.post(message['transfer_url'], {'agent': 'zainab'}, status=404)
        transferred = self.post(message['transfer_url'], {'agent': message['transfer_agent']})
        self.assertEqual(transferred['agent'], 'chidi')
        self.assertEqual(transferred['case_id'], str(self.case.pk))
        self.assertEqual(transferred['django_url'], '/assistant/' + transferred['conversation_id'])
        completed = self.client.get(read).json()
        self.assertEqual(completed['transfer_url'], transferred['django_url'])
        self.assertNotIn('transfer_agent', completed)
        self.assertEqual(self.post(message['transfer_url'], {'agent': 'chidi'})['conversation_id'],
                         transferred['conversation_id'])
        Grant.objects.filter(user=self.actor, case=self.case, action='finance.read').update(active=False)
        revoked = self.client.get(read).json()
        self.assertIsNone(revoked['transfer_url'])
        self.assertNotIn('transfer_agent', revoked)
        self.assertEqual(self.client.get(BASE + '/conversations/' + transferred['conversation_id']).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(read).status_code, 404)

    def test_shared_bid_hides_source_project_and_requires_current_release_and_reader_scope(self):
        owner, source, *_ = bid_fixture('SHARED-PRIVATE', context=(self.other, self.another))
        bid = RFPCase.objects.get(case=source)
        note = 'The client asked for a Wednesday training session.'
        bid_sharing.record_note(owner, source, bid.pk, note, uuid4())
        release = bid_sharing.set_visibility(owner, source, bid.pk, 'public', 0)
        path = self.open()
        citation = next(row for row in self.client.get(path).json()['available_sources']
                        if row['label'] == 'Original bid · SHARED-PRIVATE')
        href = citation['django_url']
        self.assertEqual(href, f'/api/v1/projects/{self.case.pk}/assistant/shared-bids/{bid.pk}/releases/{release.pk}')
        self.assertNotIn(str(source.pk), href)
        response = self.client.get(href)
        self.assertContains(response, note)
        self.assertNotContains(response, str(source.pk))
        self.assertEqual(set(response.json()), {'title', 'scope', 'entries'})
        self.assertEqual(self.client.post(href).status_code, 405)
        self.assertEqual(self.client.get(href.replace(str(self.case.pk), str(source.pk))).status_code, 404)
        self.client.force_login(owner)
        self.assertEqual(self.client.get(href).status_code, 404)
        own = AssistantConversation.objects.create(actor=owner, case=source, persona='tola')
        self.assertEqual(bid_sharing.chat_sources(own)[0]['url'], f'/received-bids/{source.pk}')
        self.client.force_login(self.actor)
        private = bid_sharing.set_visibility(owner, source, bid.pk, 'private', release.pk)
        self.assertEqual(self.client.get(href).status_code, 404)
        self.assertNotContains(self.client.get(path), 'Original bid · SHARED-PRIVATE')
        replacement = bid_sharing.set_visibility(owner, source, bid.pk, 'public', private.pk)
        self.assertEqual(self.client.get(href).status_code, 404)
        new_url = href.rsplit('/', 1)[0] + '/' + str(replacement.pk)
        self.assertContains(self.client.get(new_url), note)
        Grant.objects.filter(user=self.actor, case=self.case, action='rfp.read').update(active=False)
        self.assertEqual(self.client.get(new_url).status_code, 404)

    def test_links_distinguish_record_identity_and_the_seven_private_download_routes(self):
        project = self.case.pk
        self.assertEqual(record_href('invoice', project, 17), f'/finance/invoices/{project}/17')
        self.assertEqual(record_href('payroll_report', project, 17), f'/projects/{project}/payroll/reports/17')
        self.assertEqual(record_href('finance_figure', project, 17, document_id=19),
                         f'/api/v1/projects/{project}/finance-readings/19')
        self.assertEqual(record_href('work', project, 17), '/work/17')
        self.assertEqual(record_href('bid', project, 17), f'/received-bids/{project}')
        for field, tab in [('meeting', 'registers'), ('milestone', 'milestones'), ('change', 'registers'),
                           ('handoff', 'money'), ('ledger', 'accounts'), ('packet', 'documents')]:
            self.assertEqual(record_href(field, project, 17), f'/projects/{project}/{tab}')
        for route, args in [('chat_finance_original', [uuid4()]), ('case_upload_download', [project, 1]),
                            ('design_template_download', [project, 1]), ('rfp_intake_attachment', [project, 1]),
                            ('factory_invoice_milestone_proof', [1, 1]), ('finance_bank_proof', [project, 1, 1, 'report']),
                            ('design_reminder_download', [project, 1, 1, 'pdf'])]:
            with self.subTest(route=route):
                response = self.client.get(reverse(route, args=args))
                self.assertEqual(response.status_code, 401)
                self.assertIn('no-store', response['Cache-Control'])
