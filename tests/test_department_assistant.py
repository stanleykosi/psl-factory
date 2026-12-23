import hashlib
import json
import os
from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase

from adapters.commercial_intake import FIELDS as COMMERCIAL_SOURCES
from apps.agents import assistant
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.agents.models import CaseUpload
from apps.documents.contracts import digest
from apps.identity.models import Grant
from tests.factory_helpers import fixture
from tests.helpers import setup_case


CHAT = '/api/v1/assistant'


@patch.dict(os.environ, {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
class DepartmentAssistantTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        data = fixture(username='department-assistant')
        cls.actor, cls.case = data['actor'], data['case']
        cls.work = data['work']
        cls.other, cls.other_case = setup_case(username='other-assistant')

    def post(self, url, body, status=200):
        response = self.client.post(url, body, content_type='application/json')
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def read(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def start(self, persona, *, case=None):
        # These fixtures use explicit project grants. Never widen them to a department chat.
        case = case or self.case
        key = uuid4()
        row = self.post(f'{CHAT}/conversations', {
            'agent': persona, 'case_id': str(case.pk), 'scope': 'project', 'idempotency_key': str(key),
        })
        self.assertEqual(row['conversation_id'], str(key))
        self.assertEqual(row['django_url'], f'/assistant/{key}')
        self.assertEqual((row['case_id'], row['agent'], row['scope']), (str(case.pk), persona, 'project'))
        return AssistantConversation.objects.get(pk=key, case=case, persona=persona)

    def ask(self, conversation, key, question, sources=()):
        result = self.post(f'{CHAT}/conversations/{conversation.pk}/messages', {
            'text': question, 'idempotency_key': str(key), 'source_keys': list(sources),
        }, 202)
        self.assertEqual(result['message_id'], str(key))
        self.assertEqual(result['message']['id'], str(key))
        self.assertEqual(result['message']['question'], question)
        return result['message']

    def proposal(self, conversation, key, line):
        turn = f'{CHAT}/turns/{key}'
        message = self.read(turn)
        self.assertEqual(message['status'], 'answered')
        self.assertEqual(message['draft_url'], f'/assistant/{conversation.pk}?assistant_turn={key}')
        self.assertEqual(self.read(f'{CHAT}/conversations/{conversation.pk}')['messages'][0], message)
        draft = self.read(turn + '/draft')
        self.assertEqual(draft['django_url'], message['draft_url'])
        self.assertEqual((draft['case_id'], draft['line']), (str(conversation.case_id), line))
        self.assertIsNone(draft['draft'])
        self.assertIsNone(draft['draft_version'])
        self.assertIsNone(draft['started_work_id'])
        options = self.read(turn + '/draft-options')
        self.assertEqual((options['line'], options['case_revision']), (line, draft['case_revision']))
        return turn, options

    def test_all_staff_agents_leave_generation_length_unset_and_return_long_cited_answers_in_full(self):
        """Keep the existing test selector. AG-15 now caps generation while preserving complete cited answers."""
        self.client.force_login(self.actor)
        answer = 'This recorded project update is ready for the team to review. ' * 120
        payload = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(
            {'answer': answer, 'citations': ['S1'], 'next_work': ''})}}]}
        for persona in ('tola', 'chidi', 'zainab'):
            with self.subTest(persona=persona):
                chat = self.start(persona)
                url = f'/api/v1/assistant/conversations/{chat.pk}'
                queued = self.client.post(url + '/messages', {'text': 'Summarise my records.',
                    'idempotency_key': str(uuid4())}, content_type='application/json')
                self.assertEqual(queued.status_code, 202, queued.content)
                with patch('adapters.openrouter.urlopen', return_value=BytesIO(json.dumps(payload).encode())) as request:
                    self.assertTrue(assistant.worker_once())
                body = json.loads(request.call_args.args[0].data)
                self.assertEqual(body['max_tokens'], 16384)
                self.assertFalse({'max_completion_tokens', 'max_output_tokens'} & body.keys())
                turn = self.client.get(url).json()['messages'][0]
                self.assertEqual((turn['status'], turn['answer']), ('answered', answer.strip()))
                self.assertEqual(len(turn['sources']), 1)

    def test_api_image_reaches_the_provider_with_source_context_and_only_owner_can_send_it(self):
        self.client.force_login(self.actor)
        conversation = self.start('tola')
        url = f'/api/v1/assistant/conversations/{conversation.pk}'
        data = bytes.fromhex(
            '89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02'
            '0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082')
        upload_fields = {'case': self.case, 'sha256': hashlib.sha256(data).hexdigest(),
                         'size': len(data), 'name': 'supplied.png'}
        upload = CaseUpload.objects.create(actor=self.actor, key='assistant-test-image', **upload_fields)
        foreign = CaseUpload.objects.create(actor=self.other, key='assistant-test-foreign', **upload_fields)
        sources, _ = assistant.tool_context(conversation)
        selected = next(item for item in sources if item['label'] == 'Workspace')
        body = {'text': 'Read the image with this project context.', 'idempotency_key': str(uuid4()),
                'source_keys': [digest(selected)], 'image_upload_ids': [upload.pk]}
        with patch('adapters.case_uploads.read', return_value=data) as storage:
            denied = self.client.post(url + '/messages', {**body, 'image_upload_ids': [foreign.pk]},
                                      content_type='application/json')
            self.assertEqual(denied.status_code, 422, denied.content)
            storage.assert_not_called()
            for _ in range(2):
                accepted = self.client.post(url + '/messages', body, content_type='application/json')
                self.assertEqual(accepted.status_code, 202, accepted.content)
            with patch('adapters.openrouter.completion', return_value={
                'answer': 'The image shows the sample.', 'citations': ['S1', 'S2'], 'next_work': '',
            }) as provider:
                self.assertTrue(assistant.worker_once())
            request = provider.call_args.args[2]
            self.assertIn('Workspace', request[0]['text'])
            self.assertTrue(request[-1]['image_url']['url'].startswith('data:image/png;base64,'))
        result = self.client.get(url).json()['messages'][0]
        self.assertEqual(result['image_upload_ids'], [upload.pk])
        self.assertEqual(len(result['sources']), 2)
        self.assertIsNotNone(result['started_at'])
        self.assertIsNotNone(result['finished_at'])
        Grant.objects.filter(case=self.case, user=self.actor, action='evidence.add').update(active=False)
        self.assertIsNone(self.client.get(url).json()['messages'][0]['answer'])

    def test_conversation_replays_the_same_two_selected_records_and_hides_revoked_sources(self):
        self.client.force_login(self.actor)
        conversation = self.start('tola')
        url = f'{CHAT}/conversations/{conversation.pk}'
        thread = self.read(url)
        self.assertEqual(thread['messages'], [])
        self.assertFalse(thread['questions_only'])
        selected = [item for item in thread['available_sources']
                    if item['label'] in ('Workspace', 'Commercial requirements')]
        self.assertEqual(len(selected), 2)
        focus = [item['key'] for item in selected]
        key = uuid4()
        for sources in (focus, focus[::-1]):
            queued = self.ask(conversation, key, 'Use both selected sources', sources)
            self.assertEqual(queued['status'], 'queued')
        self.assertEqual(conversation.turns.count(), 1)
        self.assertEqual(conversation.turns.get().selected_sources, sorted(focus))
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'A synthetic answer using both sources.', 'citations': ['S1', 'S2'], 'next_work': '',
        }) as model:
            self.assertTrue(assistant.worker_once())
            self.assertEqual([item['label'] for item in model.call_args.args[3]], [item['label'] for item in selected])
        message = self.read(url)['messages'][0]
        self.assertEqual(message['answer'], 'A synthetic answer using both sources.')
        self.assertEqual(message['sources'], [{'label': item['label'], 'django_url': item['django_url']}
                                             for item in selected])
        Grant.objects.filter(case=self.case, user=self.actor, action='commercial.read').update(active=False)
        after = self.read(url)
        self.assertNotIn('Commercial requirements', [item['label'] for item in after['available_sources']])
        for revoked in (after['messages'][0], self.read(f'{CHAT}/turns/{key}')):
            self.assertEqual(revoked['status'], 'source_changed')
            self.assertIsNone(revoked['answer'])
            self.assertEqual(revoked['sources'], [])

    def test_authorized_finance_answer_links_to_native_intake_and_replays(self):
        self.client.force_login(self.actor)
        conversation = self.start('chidi')
        url = f'{CHAT}/conversations/{conversation.pk}'
        key = uuid4()
        for _ in range(2):
            queued = self.ask(conversation, key, 'Can I prepare an invoice for the milestone?')
            self.assertEqual(queued['status'], 'queued')
        self.assertEqual(conversation.turns.count(), 1)
        self.assertEqual(self.read(url)['messages'], [queued])
        self.assertIsNone(queued['answer'])
        self.assertIsNone(queued['draft_url'])
        request = self.work.request
        sources, _ = assistant.tool_context(conversation)
        citation = next(f'S{i}' for i, item in enumerate(sources, 1)
                        if item.get('record') == {'field': 'handoff', 'pk': request['handoff']})
        reply = {'answer': 'Finance has a milestone handoff. Choose the exact source for invoice preparation.',
                 'citations': [citation], 'next_work': 'pmo-finance/v1'}
        with patch('adapters.openrouter.answer', return_value=reply) as model:
            self.assertTrue(assistant.worker_once())
            self.assertFalse(assistant.worker_once())
            model.assert_called_once()
            self.assertIn('pmo-finance/v1', model.call_args.args[4])
        turn = AssistantTurn.objects.get(pk=key)
        self.assertEqual(turn.status, 'answered')
        self.assertEqual(assistant.cited_record(turn, 'handoff'), request['handoff'])
        base, options = self.proposal(conversation, key, 'pmo-finance/v1')
        self.assertEqual(self.read(base)['sources'][0]['label'], 'Milestone handoff')
        self.assertEqual(options['source_options_url'], f'/api/v1/projects/{self.case.pk}/intake-sources?line=pmo-finance%2Fv1')
        for field in ('handoff', 'coverage'):
            choices = self.read(options['source_options_url'] + '&field=' + field + '_id')
            self.assertIn(request[field], [item['id'] for item in choices['items']])
        fields = {'reference': request['reference'], 'mode': 'completion', 'coverage': request['coverage'],
                  'handoff': request['handoff'], 'preparation': None, 'invoice': None, 'due_date': None}
        payload = {'line': 'pmo-finance/v1', 'case_revision': options['case_revision'],
                   'draft_version': None, 'draft': fields}
        first = {**payload, 'draft': {**fields, 'reference': 'DRAFT-ONE'}}
        saved = self.post(base + '/draft', first)
        self.assertEqual((saved['draft_version'], saved['draft']), (1, first['draft']))
        self.assertEqual(self.read(base + '/draft'), saved)
        self.assertEqual(self.read(url)['messages'][0]['draft_url'], saved['django_url'])
        second = {**payload, 'draft_version': 1}
        for _ in range(2):
            saved = self.post(base + '/draft', second)
            self.assertEqual((saved['draft_version'], saved['draft']), (2, fields))
        self.assertEqual(list(turn.draft_versions.order_by('number').values_list('number', flat=True)), [1, 2])
        stale = {**first, 'draft': {**fields, 'reference': 'STALE-DRAFT'}}
        self.assertIn('A newer draft is available', self.post(base + '/draft', stale, 422)['message'])
        confirmed = {**payload, 'draft_version': 2, 'background': True}
        changed = {**confirmed, 'draft': {**fields, 'reference': 'UNSAVED'}}
        self.assertIn('Save your current draft', self.post(base + '/start', changed, 422)['message'])
        self.assertEqual(self.read(base + '/draft'), saved)
        for _ in range(2):
            self.assertEqual(self.post(base + '/start', confirmed)['work_id'], self.work.pk)
        turn.refresh_from_db()
        self.assertEqual(turn.started_work_id, self.work.pk)
        self.assertEqual(turn.started_draft.number, 2)
        self.assertEqual(self.work.background_progress.status, 'queued')
        linked = self.read(url)['messages'][0]
        self.assertEqual(linked['started_work_id'], self.work.pk)
        self.assertIsNone(linked['draft_url'])
        started = self.read(base + '/draft')
        self.assertEqual((started['started_work_id'], started['draft_version']), (self.work.pk, 2))
        self.client.force_login(self.other)
        for private in (url, base, base + '/draft', base + '/draft-options'):
            self.assertEqual(self.client.get(private).status_code, 404)
        self.post(base + '/start', confirmed, 404)

    def test_no_citations_replace_provider_claim_and_offer_a_new_question(self):
        self.client.force_login(self.actor)
        conversation = self.start('zainab')
        key = uuid4()
        self.ask(conversation, key, 'What is the salary in a record I do not have?')
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Invented private amount', 'citations': [], 'next_work': '',
        }):
            self.assertTrue(assistant.worker_once())
        answer = self.read(f'{CHAT}/turns/{key}')
        self.assertEqual(answer['status'], 'answered')
        self.assertEqual(answer['answer'], assistant.INSUFFICIENT_EVIDENCE)
        self.assertNotIn('Invented private amount', json.dumps(answer))
        self.assertEqual(answer['sources'], [])
        self.assertIsNone(answer['draft_url'])
        self.assertIsNone(answer['transfer_url'])
        self.assertEqual(self.ask(conversation, uuid4(), 'Which records are available?')['status'], 'queued')

    def test_personas_check_current_scope_and_hold_invalid_provider_output(self):
        self.client.force_login(self.actor)
        for persona in ('tola', 'zainab'):
            conversation = self.start(persona)
            key = uuid4()
            assistant.reserve(self.actor, conversation.pk, key, 'Which records are available to me?')
            with patch('adapters.openrouter.answer', return_value={
                'answer': 'Invalid reference', 'citations': ['S999'], 'next_work': '',
            }):
                self.assertTrue(assistant.worker_once())
            self.assertEqual(AssistantTurn.objects.get(pk=key).status, 'held')
        finance = self.start('chidi')
        key = uuid4()
        assistant.reserve(self.actor, finance.pk, key, 'What can I see?')
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        with patch('adapters.openrouter.answer') as model:
            self.assertTrue(assistant.worker_once())
            model.assert_not_called()
        self.assertEqual(AssistantTurn.objects.get(pk=key).status, 'held')
        self.assertEqual(self.client.get(f'{CHAT}/conversations/{finance.pk}').status_code, 404)
        self.assertEqual(self.client.get(f'{CHAT}/turns/{key}').status_code, 404)

    def test_commercial_draft_pins_requirements_and_replays_the_native_start(self):
        from apps.pmo import commercial_intake

        self.client.force_login(self.actor)
        conversation = self.start('tola')
        source = next(item for item in assistant.tool_context(conversation)[0] if item['label'] == 'Commercial requirements')
        key = uuid4()
        self.ask(conversation, key, 'Prepare commercial work', [digest(source)])
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'The requirements are available.', 'citations': ['S1'], 'next_work': 'commercial/v1',
        }):
            self.assertTrue(assistant.worker_once())
        base, options = self.proposal(conversation, key, 'commercial/v1')
        requirements = source['record']['pk']
        turn = AssistantTurn.objects.get(pk=key)
        self.assertEqual(assistant.cited_record(turn, 'requirements'), requirements)
        self.assertIn('requirements', [item['key'] for item in options['fields']])
        choices = self.read(base + '/draft-options?field=requirements')
        self.assertIn(requirements, [item['id'] for item in choices['items']])
        fields = {**dict.fromkeys(COMMERCIAL_SOURCES), 'reference': 'New proposal',
                  'requirements': requirements, 'predecessor': options['predecessor_id']}
        data = {'line': 'commercial/v1', 'case_revision': options['case_revision'], 'draft_version': None,
                'draft': fields}
        unpinned = {**data, 'draft': {**fields, 'requirements': None}}
        self.assertIn('different source', self.post(base + '/draft', unpinned, 422)['message'])
        self.assertFalse(turn.draft_versions.exists())
        saved = self.post(base + '/draft', data)
        self.assertEqual((saved['draft_version'], saved['draft']), (1, fields))
        confirmed = {**data, 'draft_version': 1, 'background': True}
        changed = {**confirmed, 'draft': {**fields, 'reference': 'Unsaved edit'}}
        self.assertIn('Save your current draft', self.post(base + '/start', changed, 422)['message'])
        work_id = self.post(base + '/start', confirmed)['work_id']
        self.assertEqual(self.post(base + '/start', confirmed)['work_id'], work_id)
        turn.refresh_from_db()
        self.assertEqual(turn.started_work_id, work_id)
        self.assertEqual(turn.started_draft.number, 1)
        native = commercial_intake.latest(self.case)
        self.assertEqual(turn.started_work.request['intake'], native.pk)
        actual = commercial_intake.read(self.actor, self.case, native)
        self.assertEqual(actual['requirements'], requirements)
        self.assertIsNone(actual['sow'])

    def test_assistant_no_longer_offers_rfp_response_as_next_work(self):
        # D-242 (9 Dec 2026): RFP response is removed from Start work; the assistant does not propose it either.
        from tests.factory_rfp_helpers import configured

        fixture = configured()
        actor, case = fixture['actor'], fixture['case']
        conversation = AssistantConversation.objects.create(actor=actor, case=case, persona='tola')
        context = assistant.tool_context(conversation)[0]
        self.assertFalse([item for item in context if item['label'] == 'Received bid request'])

    def test_department_transfer_is_confirmed_and_uses_its_own_sources(self):
        self.client.force_login(self.actor)
        conversation = self.start('tola')
        key = uuid4()
        question = 'Which milestone can Finance invoice?'
        assistant.reserve(self.actor, conversation.pk, key, question)
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Ask Finance for the milestone handoff.', 'citations': ['S1'], 'next_work': 'assistant:chidi',
        }):
            self.assertTrue(assistant.worker_once())
        thread = f'{CHAT}/conversations/{conversation.pk}'
        projected = self.read(thread)['messages'][0]
        transfer_url = projected['transfer_url']
        self.assertEqual(transfer_url, f'{CHAT}/turns/{key}/transfer')
        self.assertEqual(projected['transfer_agent'], 'chidi')
        self.assertEqual(self.client.get(transfer_url).status_code, 405)
        self.post(transfer_url, {'agent': 'zainab'}, 404)
        self.client.force_login(self.other)
        self.post(transfer_url, {'agent': 'chidi'}, 404)
        self.assertFalse(AssistantConversation.objects.filter(persona='chidi').exists())
        self.client.force_login(self.actor)
        outcome = self.post(transfer_url, {'agent': 'chidi'})
        replay = self.post(transfer_url, {'agent': 'chidi'})
        for field in ('conversation_id', 'django_url', 'agent', 'case_id', 'scope'):
            self.assertEqual(replay[field], outcome[field])
        target = AssistantConversation.objects.get(persona='chidi')
        self.assertEqual((target.actor, target.case, target.scope), (self.actor, self.case, 'project'))
        self.assertEqual(target.turns.get().question, question)
        self.assertEqual(outcome['conversation_id'], str(target.pk))
        completed = self.read(thread)['messages'][0]
        self.assertEqual(completed['transfer_url'], f'/assistant/{target.pk}')
        self.assertNotIn('transfer_agent', completed)
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Finance has a milestone handoff.', 'citations': ['S2'], 'next_work': 'pmo-finance/v1',
        }) as model:
            self.assertTrue(assistant.worker_once())
            self.assertEqual(model.call_args.args[1], 'Finance')
            self.assertEqual(model.call_args.args[5], [])
            self.assertIn('Milestone handoff', [item['label'] for item in model.call_args.args[3]])
        self.assertEqual(target.turns.get().status, 'answered')

    def test_focused_question_transmits_only_selected_current_record(self):
        self.client.force_login(self.actor)
        conversation = self.start('chidi')
        sources, _ = assistant.tool_context(conversation)
        handoff = next(source for source in sources if source.get('record', {}).get('field') == 'handoff')
        key = uuid4()
        question = 'What does this source prove?'
        refused = self.post(f'{CHAT}/conversations/{conversation.pk}/messages', {
            'text': question, 'idempotency_key': str(key), 'source_keys': ['f' * 64],
        }, 422)
        self.assertIn('selected record changed or is no longer available', refused['message'])
        self.assertFalse(conversation.turns.exists())
        self.ask(conversation, key, question, [digest(handoff)])
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'The selected completion was received.', 'citations': ['S1'], 'next_work': '',
        }) as model:
            self.assertTrue(assistant.worker_once())
            self.assertEqual(len(model.call_args.args[3]), 1)
            self.assertEqual(model.call_args.args[3][0]['label'], 'Milestone handoff')
        self.assertEqual(AssistantTurn.objects.get(pk=key).sources, [handoff])

    def test_confirmation_cannot_link_a_different_existing_planning_request(self):
        from tests.test_factory_planning import setup

        planning = setup(configured=False, department_configured=False)
        actor, case, packet, work = (planning[key] for key in ('a', 'c', 'packet', 'work'))
        self.client.force_login(actor)
        conversation = self.start('tola', case=case)
        source = next(item for item in assistant.tool_context(conversation)[0]
                      if item.get('record') == {'field': 'packet', 'pk': packet.pk})
        key = uuid4()
        self.ask(conversation, key, 'Prepare Planning', [digest(source)])
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'The selected packet is available.', 'citations': ['S1'], 'next_work': 'planning/v1',
        }):
            self.assertTrue(assistant.worker_once())
        base, options = self.proposal(conversation, key, 'planning/v1')
        choices = self.read(base + '/draft-options?field=packet')
        self.assertIn(packet.pk, [item['id'] for item in choices['items']])
        fields = {'packet': packet.pk, 'reference': 'DIFFERENT-PLAN'}
        data = {'line': 'planning/v1', 'case_revision': options['case_revision'], 'draft': fields,
                'draft_version': None, 'background': False}
        denied = self.post(base + '/start', data, 422)
        self.assertIn('Planning work already exists with different intake details', denied['message'])
        turn = AssistantTurn.objects.get(pk=key)
        self.assertIsNone(turn.started_work_id)
        self.assertFalse(turn.draft_versions.exists())
        matched = {**data, 'draft': {**fields, 'reference': work.request['reference']}}
        self.assertEqual(self.post(base + '/start', matched)['work_id'], work.pk)
        turn.refresh_from_db()
        self.assertEqual(turn.started_work_id, work.pk)
        self.assertEqual(turn.started_draft.payload, matched['draft'])
