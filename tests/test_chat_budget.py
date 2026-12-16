"""Budget capture, independent decision and first-seal contracts for Railway."""
import json
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from apps.agents import chat_budget as chat
from apps.agents.assistant_models import AssistantConversation
from apps.agents.upload_views import upload_file
from apps.finance import analysis
from apps.finance.models import FinanceBudget, FinancePerformanceDecision, FinancePeriod
from apps.identity.models import Grant

from .finance_analysis_helpers import fixture, pipeline
from .finance_performance_helpers import fixture_performance
from .helpers import rev


class BudgetChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        data = fixture_performance()
        cls.actor, cls.case, cls.csv = data[0], data[1], data[4]['csv']
        cls.room = AssistantConversation.objects.create(case=cls.case, actor=cls.actor, persona='chidi')

    def ask(self, question, prior=None, upload=None):
        state = json.loads(json.dumps(prior.state)) if prior else {}
        if upload:
            state['attachments'] = [upload.pk]
        self.assertTrue(chat.matches(question, state), question)
        return chat.handle(self.room, question, state, str(uuid4()))

    def source(self):
        step = self.ask('Start F11')
        for answer in ('SYNTHETIC-BUDGET', 'Monthly', 'now', 'accrual', 'Complete'):
            step = self.ask(answer, step)
        self.assertEqual(step.upload_case_id, str(self.case.pk), step.answer)
        return step

    def test_capture_existing_evidence_then_review_separately(self):
        step = self.ask('Option 1', self.ask('Option 1', self.source()))
        self.assertIn('v2', step.answer)
        self.assertEqual(FinanceBudget.objects.count(), 1)
        saved = self.ask(chat.CONFIRM[chat.CAPTURE], step)
        self.assertEqual(saved.status, 'Saved', saved.answer)
        self.assertFalse(chat.current(self.room, step.state))
        self.assertIn('changed', self.ask(chat.CONFIRM[chat.CAPTURE], step).answer)
        budget = FinanceBudget.objects.get(number=2)
        self.assertFalse(FinancePerformanceDecision.objects.filter(budget=budget).exists())
        review = self.ask(chat.REVIEW)
        for answer in ('Option 1', 'Approve', 'Finance', 'Option 1', 'Reviewed this budget version.'):
            review = self.ask(answer, review)
        self.assertIn(chat.CONFIRM[chat.REVIEW], review.suggestions, review.answer)
        receipt = self.ask(chat.CONFIRM[chat.REVIEW], review)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        self.assertEqual(FinancePerformanceDecision.objects.get(budget=budget).verdict, 'approve')

    def test_distinct_private_uploads_pinned_to_proposal(self):
        files = {'budget.csv': self.csv.encode(), 'approval.txt': b'Synthetic owner sign-off.'}
        with patch('adapters.case_uploads.put'), patch('adapters.case_uploads.read', side_effect=lambda u: files[u.name]):
            source, approval = [upload_file(self.actor, self.case, SimpleUploadedFile(name, raw))
                                for name, raw in files.items()]
            step = self.ask('Attached', self.source(), source)
            self.assertEqual(step.state.get('asking'), 'finance_budget_approval', step.answer)
            proposal = self.ask('Attached', step, approval)
            self.assertIn(chat.CONFIRM[chat.CAPTURE], proposal.suggestions, proposal.answer)
            self.assertEqual(self.case.evidence.filter(kind='finance_budget').count(), 1)
            result = self.ask(chat.CONFIRM[chat.CAPTURE], proposal)
        self.assertEqual(result.status, 'Saved', result.answer)
        budget = FinanceBudget.objects.get(number=2)
        self.assertEqual(budget.evidence.body, self.csv)
        self.assertEqual(budget.approval_evidence.body, 'Synthetic owner sign-off.')

    def test_revoked_access_and_unavailable_second_seal(self):
        step = self.ask('Option 1', self.ask('Option 1', self.source()))
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.budget').update(active=False)
        self.assertFalse(chat.current(self.room, step.state))
        self.assertEqual(self.ask(chat.CONFIRM[chat.CAPTURE], step).status, 'Check required')
        self.assertEqual(FinanceBudget.objects.count(), 1)
        self.assertIn('Request restatement', self.ask(chat.SEAL).suggestions)
        self.assertEqual(FinancePeriod.objects.count(), 1)


class FirstSealChatTests(TestCase):
    def test_requires_current_output_review_and_confirmation(self):
        actor, case, proof, _, _, source, _, _ = fixture()
        run = pipeline(actor, case, source)[2]
        room = AssistantConversation.objects.create(case=case, actor=actor, persona='chidi')

        def ask(question, last=None):
            return chat.handle(room, question, last.state if last else {}, str(uuid4()))

        self.assertEqual(ask('Option 1', ask(chat.SEAL)).status, 'Check required')
        analysis.review(actor, case.pk, 'output', run.pk, 'Finance', 'approve',
                        proof['finance_review'].pk, 'Reviewed the monthly output.', rev(case))
        proposal = ask('Option 1', ask(chat.SEAL))
        self.assertIn(chat.CONFIRM[chat.SEAL], proposal.suggestions, proposal.answer)
        self.assertFalse(FinancePeriod.objects.exists())
        receipt = ask(chat.CONFIRM[chat.SEAL], proposal)
        self.assertEqual(receipt.status, 'Sealed', receipt.answer)
        self.assertEqual(FinancePeriod.objects.get().run_id, run.pk)
