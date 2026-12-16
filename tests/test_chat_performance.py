"""F10 and F24–26 chat contract exercises against native sealed results and budgets."""
import json
from uuid import uuid4

from django.test import TestCase

from apps.agents import chat_performance as chat
from apps.agents.assistant_models import AssistantConversation
from apps.core.services import add_evidence
from apps.finance.models import FinancePerformance, FinancePerformanceDecision
from apps.identity.models import Grant

from .finance_performance_helpers import fixture_performance


class PerformanceChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        data = fixture_performance()
        cls.actor, cls.case, cls.period, cls.budget = data[0], data[1], data[8], data[9]
        cls.room = AssistantConversation.objects.create(actor=cls.actor, case=cls.case, persona='chidi')

    def ask(self, question, last=None):
        state = json.loads(json.dumps(last.state)) if last else {}
        self.assertTrue(chat.matches(question, state), question)
        return chat.handle(self.room, question, state, str(uuid4()))

    def proposal(self, month='2026-10', budget='Option 1'):
        step = self.ask('Start F24')
        self.assertEqual(step.state.get('asking'), 'period', step.answer)
        step = self.ask(month, step)
        self.assertEqual(step.state.get('asking'), 'budget', step.answer)
        proposal = self.ask(budget, step)
        self.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
        return proposal

    def test_native_process_entrances_and_review(self):
        for code in ('F10', 'F24', 'F25', 'F26'):
            self.assertTrue(chat.matches('Start ' + code, {}))
        proposal = self.proposal()
        self.assertFalse(FinancePerformance.objects.exists())
        result = self.ask(chat.CONFIRM, proposal)
        self.assertEqual(result.status, 'Calculated', result.answer)
        self.assertTrue(chat.current(self.room, result.state))
        report = FinancePerformance.objects.get()
        self.assertEqual(report.request['period_ids'], [self.period.pk])
        self.assertEqual(report.request['budget_id'], self.budget.pk)
        self.assertIn('609.99', result.answer)
        self.assertIn('109.99', result.answer)
        self.assertTrue(any('alpha' in row['label'] for row in result.comparison['rows']))
        self.assertIn('changed', self.ask(chat.CONFIRM, proposal).answer)
        self.assertEqual(FinancePerformance.objects.count(), 1)
        step = self.ask(chat.REVIEW)
        for answer in ['Option 1', 'Approve', 'Finance', 'Option 1', 'Exact version reviewed.']:
            step = self.ask(answer, step)
        self.assertIn(chat.DECIDE, step.suggestions, step.answer)
        receipt = self.ask(chat.DECIDE, step)
        self.assertEqual(receipt.status, 'Recorded', receipt.answer)
        self.assertEqual(FinancePerformanceDecision.objects.get(performance=report).verdict, 'approve')

    def test_missing_month_and_skipped_budget_stay_unknown(self):
        proposal = self.proposal(month='2026-11', budget='Skip')
        self.assertIn('Missing sealed months', proposal.answer)
        self.assertIn('Budget and variance will be unknown', proposal.answer)
        self.assertFalse(FinancePerformance.objects.exists())
        reply = self.ask(chat.CONFIRM, proposal)
        self.assertEqual(reply.status, 'Needs attention', reply.answer)
        self.assertIn('actual unknown', reply.answer)
        self.assertFalse(reply.comparison)
        self.assertIsNone(FinancePerformance.objects.get().result['company']['pbt']['value'])

    def test_cancel_stale_and_revoked_confirmations_do_not_write(self):
        self.ask('Cancel', self.proposal())
        step = self.proposal()
        add_evidence(self.actor, self.case.pk, 'document', 'More source material.', 'synthetic:change')
        self.assertFalse(chat.current(self.room, step.state))
        self.assertIn('changed', self.ask(chat.CONFIRM, step).answer)
        step = self.proposal()
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.performance').update(active=False)
        self.assertFalse(chat.current(self.room, step.state))
        self.assertEqual(self.ask(chat.CONFIRM, step).status, 'Check required')
        self.assertFalse(FinancePerformance.objects.exists())
