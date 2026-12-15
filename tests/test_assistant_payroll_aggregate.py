import hashlib
import json
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from adapters.payroll_questions import TOPICS
from apps.agents import assistant
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.agents.models import CaseUpload
from apps.documents.contracts import digest
from apps.finance import payroll
from apps.finance.payroll_models import PayrollReportReceipt
from apps.identity.models import Grant
from tests.helpers import rev
from tests.payroll_helpers import capture, fixture, pipeline


@patch.dict('os.environ', {'OPENROUTER_MODEL': 'synthetic', 'OPENROUTER_API_KEY': 'synthetic'})
class AssistantPayrollAggregateTests(TestCase):
    conversations = '/api/v1/assistant/conversations'

    def open_chat(self, case, *, expected=200):
        key = uuid4()
        response = self.client.post(self.conversations, {
            'agent': 'zainab', 'case_id': case.pk, 'idempotency_key': key,
        }, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content)
        if expected != 200:
            self.assertFalse(AssistantConversation.objects.filter(pk=key).exists())
            return None
        data = response.json()
        self.assertEqual((data['conversation_id'], data['case_id'], data['agent'], data['scope']),
                         (str(key), str(case.pk), 'zainab', 'project'))
        return key

    def thread(self, key):
        response = self.client.get(f'{self.conversations}/{key}')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def previews(self):
        response = self.client.get(self.conversations)
        self.assertEqual(response.status_code, 200, response.content)
        return {row['conversation_id']: row for row in response.json()['items']}

    def ask(self, key, text, *, expected=202, **options):
        operation = uuid4()
        response = self.client.post(f'{self.conversations}/{key}/messages', {
            'text': text, 'idempotency_key': operation, **options,
        }, content_type='application/json')
        self.assertEqual(response.status_code, expected, response.content)
        if expected != 202:
            self.assertFalse(AssistantTurn.objects.filter(pk=operation).exists())
            return None
        data = response.json()
        self.assertEqual(data['message_id'], str(operation))
        self.assertEqual((data['message']['id'], data['message']['status']), (str(operation), data['status']))
        return data['message']

    def assert_withdrawn(self, message):
        self.assertEqual(message['status'], 'source_changed')
        self.assertIsNone(message['answer'])
        self.assertEqual(message['sources'], [])
        self.assertIsNone(message['result'])

    def test_report_link_and_saved_answer_keep_the_selected_publication(self):
        data = fixture()
        actor, case = data['manager'], data['case']
        *_, first = pipeline(data, 'original-report')
        payroll.receive_report(actor, case.pk, first.pk, rev(case))
        data['request'] = payroll.request(data['preparer'], case.pk, 'another-report', data['config']['request'],
                                         data['e']['payroll_need'].pk, rev(case))
        data['inputs'] = [capture(data, i) for i in (0, 1)]
        *_, second = pipeline(data, 'later-report')
        payroll.receive_report(actor, case.pk, second.pk, rev(case))
        self.client.force_login(actor)
        key = self.open_chat(case)
        # The native report operation can pin a specific received publication.
        # Subsequent ordinary messages on this thread must respect that choice.
        turn = assistant.reserve(actor, key, uuid4(), assistant.TOTALS_QUESTION, publication_id=first.pk)
        self.assertEqual(assistant.turn_context(turn)[0][0]['record']['pk'], first.pk)
        with self.assertRaises(ValidationError):
            assistant.reserve(actor, key, turn.pk, assistant.TOTALS_QUESTION, publication_id=second.pk)
        again = self.ask(key, assistant.TOTALS_QUESTION)
        self.assertEqual(again['sources'][0]['django_url'], f'/projects/{case.pk}/payroll/reports/{first.pk}')
        self.assertEqual(AssistantTurn.objects.get(pk=again['id']).sources[0]['record']['pk'], first.pk)
        newer = assistant.reserve(actor, key, uuid4(), assistant.TOTALS_QUESTION, publication_id=second.pk)
        self.assertEqual(newer.sources[0]['record']['pk'], second.pk)
        # Replacing the original publication withdraws only the superseded answer.
        payroll.publish(data['preparer'], case.pk, first.run_id, 'reissued', rev(case))
        with self.assertRaises(ValidationError):
            assistant.turn_context(turn)
        messages = {row['id']: row for row in self.thread(key)['messages']}
        self.assert_withdrawn(messages[str(turn.pk)])
        self.assert_withdrawn(messages[again['id']])
        current = messages[str(newer.pk)]
        self.assertEqual(current['status'], 'answered')
        self.assertEqual(current['answer'], newer.answer)
        self.assertEqual(current['sources'], [{'label': f'Reviewed staff-cost report {second.pk}',
                                               'django_url': f'/projects/{case.pk}/payroll/reports/{second.pk}'}])

    def test_acknowledged_report_shows_both_totals_without_private_rows_or_a_model(self):
        data = fixture(second_unit=True)
        actor, case = data['manager'], data['case']
        *_, report = pipeline(data, 'two-unit-chat')
        action = f'/api/v1/projects/{case.pk}/payroll/reports/{report.pk}'
        self.client.force_login(actor)
        pending = self.client.get(action)
        self.assertEqual(pending.status_code, 200, pending.content)
        self.assertIsNone(pending.json()['receipt_id'])
        self.assertTrue(pending.json()['can_acknowledge'])
        self.open_chat(case, expected=404)
        self.assertFalse(PayrollReportReceipt.objects.filter(publication=report).exists())
        acknowledged = self.client.post(action, {'revision': pending.json()['revision']}, content_type='application/json')
        self.assertEqual(acknowledged.status_code, 200, acknowledged.content)
        receipt = PayrollReportReceipt.objects.get(actor=actor, publication=report)
        self.assertEqual(acknowledged.json()['receipt_id'], receipt.pk)
        current = self.client.get(action).json()
        self.assertEqual((current['receipt_id'], current['can_acknowledge'], current['entity']),
                         (receipt.pk, False, 'synthetic-company'))
        with patch('adapters.openrouter.answer') as model, CaptureQueriesContext(connection) as queries:
            key = self.open_chat(case)
            message = self.ask(key, assistant.TOTALS_QUESTION)
            page = self.thread(key)
            self.assertTrue(page['questions_only'])
            self.assertEqual(page['question_options'], [assistant.TOTALS_QUESTION])
            self.ask(key, 'Read my individual payroll rows.', expected=422)
            self.ask(key, assistant.TOTALS_QUESTION, image_upload_ids=[1], expected=403)
            model.assert_not_called()
        self.assertEqual(message['status'], 'answered')
        self.assertEqual(page['messages'], [message])
        self.assertIn('Total staff cost: TEST 410.00', message['answer'])
        self.assertIn('BU-A: TEST 250.00', message['answer'])
        self.assertIn('BU-B: TEST 160.00', message['answer'])
        for private in ('E001', 'E002', 'E003', 'E004', 'TEST 70.00', 'TEST 90.00'):
            self.assertNotIn(private, json.dumps([page, current]))
        self.assertFalse(any('"finance_payrollinput"."payload"' in q['sql'] for q in queries))
        self.assertFalse(any('"finance_payrollrun"."result"' in q['sql'] for q in queries))
        self.assertEqual(AssistantTurn.objects.get(pk=message['id']).sources[0]['record']['pk'], report.pk)
        self.client.force_login(data['reviewer'])
        self.assertEqual(self.client.get(action).status_code, 403)
        self.ask(key, assistant.TOTALS_QUESTION, expected=404)
        self.assertEqual(self.client.get(f'{self.conversations}/{key}').status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/assistant/turns/{message['id']}").status_code, 404)

    def test_approved_total_comes_from_current_receipt_and_stays_inside_the_factory(self):
        from tests.helpers import activate
        from apps.policy.services import transition

        data = fixture()
        actor, case = data['manager'], data['case']
        *_, report = pipeline(data, 'approved-chat-total')
        Grant.objects.create(case=case, user=actor, action='agent.extract')
        payroll.receive_report(actor, case.pk, report.pk, rev(case))
        config = activate(data['owner'], case, 'OPS.payroll_chat_totals',
            {'fields':['eligible_total'], 'audience':'current_acknowledged_recipient', 'delivery':'local_reply_only'},
            data['e']['policy_decision'])
        self.client.force_login(actor)
        key = self.open_chat(case)
        with patch('adapters.openrouter.answer') as model:
            turn = assistant.reserve(actor, key, uuid4(), assistant.TOTALS_QUESTION)
            model.assert_not_called()
        self.assertEqual(turn.status, 'answered')
        self.assertIn(report.payload['eligible_total'], turn.answer)
        self.assertNotIn('By business unit', turn.answer)
        self.assertEqual(self.thread(key)['messages'][0]['answer'], turn.answer)
        transition(data['owner'], config.pk, 'revoked')
        page = self.thread(key)
        self.assertNotIn(assistant.TOTALS_QUESTION, page['question_options'])
        self.assertNotIn('Total staff cost:', json.dumps(page))
        self.assertEqual(self.client.get(f'/api/v1/assistant/turns/{turn.pk}').status_code, 404)
        preview = self.previews()[str(key)]
        self.assertEqual((preview['topic'], preview['last_status']), ('', None))

    def test_report_only_access_filters_sidebar_search_status_and_direct_turns_after_hr_downgrade(self):
        data = fixture()
        actor, case = data['manager'], data['case']
        *_, report = pipeline(data, 'hr-access-change')
        payroll.receive_report(actor, case.pk, report.pk, rev(case))
        for action in ('agent.extract', 'evidence.add'):
            Grant.objects.create(case=case, user=actor, action=action)
        hr = Grant.objects.create(case=case, user=actor, action='hrfinance.read')
        self.client.force_login(actor)
        key = self.open_chat(case)
        first = self.ask(key, 'Private former HR conversation title.')
        with patch('adapters.openrouter.answer', return_value={
            'answer': 'Earlier HR response.', 'citations': ['S1'], 'next_work': '',
        }) as model:
            self.assertTrue(assistant.worker_once())
            model.assert_called_once()
        total = self.ask(key, assistant.TOTALS_QUESTION)
        latest = self.ask(key, 'Private HR follow-up awaiting a response.')

        # The wording alone cannot make an older, still queued HR image visible.
        image_chat = self.open_chat(case)
        content = bytes.fromhex(
            '89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02'
            '0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082')
        upload = CaseUpload.objects.create(actor=actor, case=case, key='old-hr-attachment', name='private.png',
                                           sha256=hashlib.sha256(content).hexdigest(), size=len(content))
        with patch('adapters.case_uploads.read', return_value=content):
            image = self.ask(image_chat, TOPICS['report_coverage'], image_upload_ids=[upload.pk])
        self.assertEqual(image['image_upload_ids'], [upload.pk])
        before = self.previews()
        self.assertEqual(before[str(key)]['topic'], first['question'])
        self.assertEqual(before[str(key)]['last_status'], 'queued')
        self.assertEqual(before[str(image_chat)]['topic'], image['question'])

        Grant.objects.filter(pk=hr.pk).update(active=False)
        after = self.previews()
        self.assertNotIn(first['question'], json.dumps(after))
        self.assertEqual((after[str(key)]['topic'], after[str(key)]['last_status']),
                         (assistant.TOTALS_QUESTION, 'answered'))
        empty = after[str(image_chat)]
        self.assertEqual((empty['topic'], empty['last_status']), ('', None))
        self.assertEqual(self.thread(key)['messages'], [total])
        self.assertEqual(self.thread(image_chat)['messages'], [])
        self.assertEqual(self.client.get(f"/api/v1/assistant/turns/{total['id']}").json(), total)
        for hidden in (first, latest, image):
            self.assertEqual(self.client.get(f"/api/v1/assistant/turns/{hidden['id']}").status_code, 404)
        self.assertEqual(AssistantTurn.objects.get(pk=image['id']).image_upload_ids, [upload.pk])

    def test_received_payroll_metadata_connects_zainab_without_private_sources_or_prior_hr_chat(self):
        data = fixture()
        case, recipient, publisher = data['case'], data['manager'], data['preparer']
        _, _, _, report = pipeline(data, 'zainab-aggregate')
        Grant.objects.create(case=case, user=recipient, action='agent.extract')
        self.assertFalse(assistant.cases_for(recipient, 'zainab').filter(pk=case.pk).exists())
        self.assertFalse(Grant.objects.filter(case=case, user=recipient, active=True,
                                             action__in=['hrfinance.read', 'payroll.private.read']).exists())

        payroll.receive_report(recipient, case.pk, report.pk, rev(case))
        self.client.force_login(recipient)
        key = self.open_chat(case)
        path = f'{self.conversations}/{key}'
        conversation = AssistantConversation.objects.get(pk=key)
        with CaptureQueriesContext(connection) as queries:
            sources, next_work = assistant.tool_context(conversation)
        self.assertEqual([source['record'] for source in sources], [{'field': 'payroll_report', 'pk': report.pk}])
        self.assertFalse(next_work)
        self.assertFalse(any('"finance_payrollinput"."payload"' in query['sql'] for query in queries))
        source = sources[0]
        self.assertEqual(source['url'], f'/projects/{case.pk}/payroll/reports/{report.pk}')
        chat = self.thread(key)
        self.assertTrue(chat['questions_only'])
        self.assertEqual(chat['available_sources'], [
            {'key': digest(source), 'label': source['label'], 'django_url': source['url']}])
        self.assertNotIn(report.payload['eligible_total'], json.dumps(chat))
        report_page = self.client.get('/api/v1' + source['url'])
        self.assertEqual(report_page.status_code, 200, report_page.content)
        self.assertEqual(report_page.json()['eligible_total'], report.payload['eligible_total'])
        options = self.client.get(f'/api/v1/projects/{case.pk}/payroll/questions', {'report': report.pk})
        self.assertEqual(options.status_code, 200, options.content)
        self.assertTrue(options.json()['can_ask'])
        self.assertEqual({item['value']: item['label'] for item in options.json()['topics']}, TOPICS)
        with self.assertRaises(ValidationError):
            assistant.reserve(recipient, key, uuid4(), 'Show individual salaries or personal information.')

        question = TOPICS['report_coverage']
        answer = 'The received report covers reviewed totals by business unit.'
        self.assertIn(question, chat['question_options'])
        message = self.ask(key, question, source_keys=[digest(source)])
        self.assertEqual(message['status'], 'queued')
        with patch('adapters.openrouter.answer', return_value={'answer': answer, 'citations': ['S1'], 'next_work': ''}) as model:
            self.assertTrue(assistant.worker_once())
            model.assert_called_once()
            self.assertEqual(model.call_args.args[2:], (question,
                [{'handle': 'S1', 'label': source['label'], 'fact': source['fact']}], [], []))
            supplied = json.dumps(model.call_args.args)
            for private in ('E001', 'E002', 'A1', 'B1', 'HR handoff', 'eligible_total', 'by_bu', report.payload['eligible_total']):
                self.assertNotIn(private, supplied)
        self.assertEqual(self.thread(key)['messages'][0]['answer'], answer)
        turn_path = f"/api/v1/assistant/turns/{message['id']}"
        self.assertEqual(self.client.get(turn_path).json()['answer'], answer)

        # Revoke a different person's publication grant while the answer is
        # cached. There is no newer turn, receipt or recipient grant change.
        owner_grant = Grant.objects.filter(case=case, user=publisher, action='payroll.publish')
        self.assertEqual(owner_grant.update(active=False), 1)
        withdrawn = self.thread(key)
        self.assertEqual(withdrawn['available_sources'], [])
        self.assert_withdrawn(withdrawn['messages'][0])
        self.assert_withdrawn(self.client.get(turn_path).json())
        self.assert_withdrawn(self.client.get(path, {'compact': '1'}).json()['messages'][0])
        self.assertEqual(owner_grant.update(active=True), 1)
        self.assertEqual(self.thread(key)['messages'][0]['answer'], answer)

        self.client.force_login(publisher)
        self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_login(recipient)

        hr_reader = Grant.objects.create(case=case, user=recipient, action='hrfinance.read')
        prior_question = 'Previously recorded synthetic HR topic outside the staff-cost report.'
        prior_answer = 'An older HR-only answer tied to workspace context.'
        assistant.reserve(recipient, key, uuid4(), prior_question)
        with patch('adapters.openrouter.answer', return_value={
            'answer': prior_answer, 'citations': ['S1'], 'next_work': '',
        }) as model:
            self.assertTrue(assistant.worker_once())
            model.assert_called_once()
        self.assertIn(prior_answer, [turn['answer'] for turn in self.thread(key)['messages']])
        prior_pending = assistant.reserve(recipient, key, uuid4(), 'Earlier broad question still queued.')
        Grant.objects.filter(pk=hr_reader.pk).update(active=False)
        with patch('adapters.openrouter.answer') as model:
            self.assertTrue(assistant.worker_once())
            model.assert_not_called()
        prior_pending.refresh_from_db()
        self.assertEqual(prior_pending.status, 'held')
        visible = self.thread(key)
        self.assertTrue(visible['questions_only'])
        self.assertNotIn(prior_question, json.dumps(visible))
        self.assertNotIn(prior_answer, json.dumps(visible))
        self.assertNotIn(prior_pending.question, json.dumps(visible))
        self.assertEqual([turn['answer'] for turn in visible['messages']], [answer])
        self.assertEqual(self.client.get(f'/api/v1/assistant/turns/{prior_pending.pk}').status_code, 404)

        pending = assistant.reserve(recipient, key, uuid4(), question, digest(source))
        owner_grant.update(active=False)
        with patch('adapters.openrouter.answer') as model:
            self.assertTrue(assistant.worker_once())
            model.assert_not_called()
        self.assertEqual(AssistantTurn.objects.get(pk=pending.pk).status, 'held')
        stale = self.thread(key)
        self.assertNotIn(answer, json.dumps(stale))
        self.assert_withdrawn(next(turn for turn in stale['messages'] if turn['id'] == message['id']))
        owner_grant.update(active=True)

        pending = assistant.reserve(recipient, key, uuid4(), question, digest(source))
        Grant.objects.filter(case=case, user=recipient, action='payroll.report.read').update(active=False)
        with patch('adapters.openrouter.answer') as model:
            self.assertTrue(assistant.worker_once())
            model.assert_not_called()
        self.assertEqual(AssistantTurn.objects.get(pk=pending.pk).status, 'held')
        self.assertEqual(self.client.get(path).status_code, 404)
