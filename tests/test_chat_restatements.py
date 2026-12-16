"""F27 chat contracts with native calculation, policy, decision and period services."""
import json
from uuid import uuid4

from django.test import TestCase

from apps.agents import chat_restatements as chat
from apps.agents.assistant_models import AssistantConversation
from apps.core.services import add_evidence
from apps.finance import analysis
from apps.finance.models import FinancePeriod, FinanceRestatement
from apps.identity.models import Grant

from . import finance_analysis_helpers as accounts
from .finance_performance_helpers import fixture_performance
from .helpers import rev


class RestatementChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        a, c, proof, _, fixture, _, _, source, original = fixture_performance()[:9]
        cls.actor, cls.case, cls.original = a, c, original
        cls.room = AssistantConversation.objects.create(actor=a, case=c, persona='chidi')
        adjustment = analysis.adjustment(a, c.pk, source.pk, 'correction', 'additive',
                                         [{'account': 'sales', 'amount': '-1'}], proof['finance_adjustment'].pk,
                                         'Revised reported sales.', rev(c))
        note = proof['finance_review'].pk
        analysis.review(a, c.pk, 'adjustment', adjustment.pk, 'Finance', 'approve', note, 'Reviewed.', rev(c))
        mapped = analysis.map_source(a, c.pk, source.pk, [adjustment.pk], rev(c))
        allocated = analysis.allocate(a, c.pk, mapped.pk, accounts.METRICS, rev(c))
        cls.revised = analysis.calculate(a, c.pk, allocated.pk, rev(c))
        analysis.review(a, c.pk, 'output', cls.revised.pk, 'Finance', 'approve', note, 'Reviewed.', rev(c))
        add_evidence(a, c.pk, 'finance_restatement', 'Synthetic historical correction.', 'synthetic:rework')
        accounts.policy(a, c, 'D10.restatement_rule_id', fixture['restatement'], proof['policy_decision'])

    def ask(self, question, last=None):
        state = json.loads(json.dumps(last.state)) if last else {}
        self.assertTrue(chat.matches(question, state), question)
        return chat.handle(self.room, question, state, str(uuid4()))

    def proposal(self):
        step = self.ask('Request restatement')
        for answer in ['Option 1', 'Option 1', 'Option 1', 'Replace the incorrect sales figures.']:
            step = self.ask(answer, step)
        self.assertIn(chat.CONFIRM['request'], step.suggestions, step.answer)
        self.assertFalse(FinanceRestatement.objects.exists())
        return step

    def test_request_decision_and_successor_are_distinct(self):
        proposal = self.proposal()
        self.ask(chat.CONFIRM['request'], proposal)
        item = FinanceRestatement.objects.get()
        self.assertEqual(item.proposed_id, self.revised.pk)
        self.assertFalse(chat.current(self.room, proposal.state))
        self.assertIn('changed', self.ask(chat.CONFIRM['request'], proposal).answer)
        held = self.ask('Option 1', self.ask('Seal restatement'))
        self.assertIn('current approval', held.answer)
        step = self.ask('Review restatement')
        for answer in ['Option 1', 'Approve', 'Finance', 'Option 1', 'Authorise distinct successor.']:
            step = self.ask(answer, step)
        self.assertIn(chat.CONFIRM['review'], step.suggestions, step.answer)
        decision = self.ask(chat.CONFIRM['review'], step)
        self.assertIn('Seal restatement', decision.suggestions, decision.answer)
        self.assertEqual(FinancePeriod.objects.count(), 1)
        step = self.ask('Option 1', self.ask('Seal restatement'))
        self.assertIn(chat.CONFIRM['seal'], step.suggestions, step.answer)
        sealed = self.ask(chat.CONFIRM['seal'], step)
        self.assertIn('Sealed period', sealed.answer)
        self.assertEqual(FinancePeriod.objects.get(restatement=item).predecessor_id, self.original.pk)

    def test_cancel_and_grant_withdrawal_do_not_create_requests(self):
        step = self.proposal()
        self.ask('Cancel', step)
        self.assertFalse(FinanceRestatement.objects.exists())
        step = self.proposal()
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.restatement').update(active=False)
        self.assertFalse(chat.current(self.room, step.state))
        self.assertEqual(self.ask(chat.CONFIRM['request'], step).status, 'Check required')
        self.assertFalse(FinanceRestatement.objects.exists())
