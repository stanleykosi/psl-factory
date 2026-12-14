from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from adapters.payroll_questions import TOPICS
from apps.agents import assistant
from apps.agents.assistant_models import AssistantConversation, AssistantTurn
from apps.core.models import Case
from apps.finance.payroll_models import PayrollPublication, PayrollReportReceipt
from apps.finance.payroll_question_models import PayrollReportQuestion
from apps.identity.models import Grant
from tests import railway_assistant_payroll_aggregate_seed as seed
from tests.railway_batch_walkthrough_seed import PREVIEW_PROJECT


@patch.dict('os.environ', {'RAILWAY_PROJECT_ID': PREVIEW_PROJECT, 'RAILWAY_ENVIRONMENT_NAME': 'design-acceptance',
                         'PSL_COMPOSED_WALKTHROUGH': '1', seed.GUARD: '1'})
class AssistantPayrollAggregateWalkthroughTests(TestCase):
    def test_fixture_preserves_one_received_report_and_leaves_the_assistant_empty(self):
        trial = get_user_model().objects.create_user('psl-agent-trial')
        separate = Case.objects.create(tenant='fixture-unchanged', title='Unrelated test case', kind='project', synthetic=True)
        Grant.objects.create(case=separate, user=trial, action='case.read')
        grants = Grant.objects.filter(user=trial)
        original_grants = set(grants.values_list('case_id', 'action', 'active'))
        with patch.dict('os.environ', {seed.GUARD: '0'}), self.assertRaises(RuntimeError):
            seed.prepare()
        self.assertFalse(Case.objects.filter(pk=seed.CASE_ID).exists())

        with patch('adapters.openrouter.answer') as provider:
            sample = seed.prepare()
            self.assertEqual(seed.prepare(), dict(sample, preserved=True))
            case = Case.objects.get(pk=sample['case'], synthetic=True)
            self.assertEqual(set(grants.exclude(case=case).values_list('case_id', 'action', 'active')), original_grants)
            self.assertEqual(set(grants.filter(case=case, active=True).values_list('action', flat=True)),
                             set(seed.RECIPIENT_ACTIONS))
            self.assertFalse(AssistantConversation.objects.filter(case=case).exists())
            self.assertFalse(PayrollReportQuestion.objects.filter(case=case).exists())
            report = PayrollPublication.objects.get(request__case=case)
            self.assertEqual(report.pk, sample['report'])
            self.assertNotEqual(report.actor_id, trial.pk)
            receipt = PayrollReportReceipt.objects.get(publication=report, actor=trial)
            self.assertEqual(receipt.pk, sample['receipt'])
            self.assertEqual(report.payload['disclosure'], 'aggregate_only')

            self.client.force_login(trial)
            key = uuid4()
            start = self.client.post(sample['assistant_path'], {**sample['assistant_request'], 'idempotency_key': key},
                                     content_type='application/json')
            self.assertEqual(start.status_code, 200, start.content)
            opened = start.json()
            self.assertEqual((opened['conversation_id'], opened['case_id'], opened['agent'], opened['scope']),
                             (str(key), str(case.pk), 'zainab', 'project'))
            thread = f"{sample['assistant_path']}/{key}"
            page = self.client.get(thread)
            self.assertEqual(page.status_code, 200, page.content)
            chat = page.json()
            self.assertTrue(chat['questions_only'])
            self.assertCountEqual(chat['question_options'], [*TOPICS.values(), assistant.TOTALS_QUESTION])
            self.assertEqual(chat['messages'], [])
            self.assertEqual(len(chat['available_sources']), 1)
            source = chat['available_sources'][0]
            self.assertEqual(source['label'], f'Reviewed staff-cost report {report.pk}')
            self.assertEqual(source['django_url'], f'/projects/{case.pk}/payroll/reports/{report.pk}')
            self.assertNotIn(sample['total'], page.content.decode())
            self.assertFalse(AssistantTurn.objects.filter(conversation_id=key).exists())
            local_report = self.client.get(sample['report_path'])
            self.assertEqual(local_report.status_code, 200, local_report.content)
            current = local_report.json()
            self.assertEqual((current['id'], current['receipt_id'], current['eligible_total']),
                             (report.pk, receipt.pk, sample['total']))
            self.assertFalse(current['can_acknowledge'])
            questions = self.client.get(sample['question_path'])
            self.assertEqual(questions.status_code, 200, questions.content)
            self.assertTrue(questions.json()['can_ask'])
            self.assertEqual(questions.json()['items'], [])
            self.assertEqual({item['value']: item['label'] for item in questions.json()['topics']}, TOPICS)
            for response in (page, local_report, questions):
                self.assertNotIn('PRIVATE-ZAINAB-SAMPLE-001', response.content.decode())
                self.assertNotIn('PRIVATE-ZAINAB-SAMPLE-002', response.content.decode())

            Grant.objects.filter(case=case, user_id=sample['publisher'], action='payroll.publish').update(active=False)
            with self.assertRaises(RuntimeError):
                seed.prepare()
            conversation = AssistantConversation.objects.get(pk=key)
            self.assertEqual(assistant.tool_context(conversation), ([], []))
            self.assertEqual(self.client.get(sample['report_path']).status_code, 403)
            self.assertFalse(self.client.get(sample['question_path']).json()['can_ask'])
            self.assertEqual(self.client.get(thread).json()['available_sources'], [])
            self.assertFalse(PayrollReportQuestion.objects.filter(case=case).exists())
            self.assertEqual(PayrollReportReceipt.objects.get(publication=report, actor=trial).pk, receipt.pk)
            self.assertFalse(AssistantTurn.objects.filter(conversation_id=key).exists())
            provider.assert_not_called()
