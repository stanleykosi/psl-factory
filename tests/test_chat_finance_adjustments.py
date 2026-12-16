from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_finance_adjustments as chat
from apps.finance import analysis
from apps.finance.models import FinanceAdjustment
from apps.identity.models import Grant

from .finance_analysis_helpers import fixture
from .helpers import rev


class AdjustmentChat(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, cls.evidence, _, _, cls.source, _, _ = fixture()

    def setUp(self):
        self.c = SimpleNamespace(pk=31, actor=self.actor, case=self.case, case_id=self.case.pk,
                                 persona='chidi', scope='project')
        self.state = {}

    def say(self, text):
        self.assertTrue(chat.matches(text, self.state), text)
        response = chat.handle(self.c, text, self.state, 'turn')
        self.state = response.state
        self.assertTrue(chat.current(self.c, self.state), response.answer)
        return response

    def draft(self):
        self.say(chat.CREATE)
        self.say('ADJ-1')
        self.say('Reclassification')
        unbalanced = self.say('direct_cost = 10')
        self.assertIn('net to zero', unbalanced.answer)
        self.say('direct_cost = 10 | shared_opex = -10')
        proposal = self.say('Move shared cost to direct cost per supporting schedule.')
        self.assertIn('Confirm reporting adjustment', proposal.suggestions, proposal.answer)
        self.assertFalse(FinanceAdjustment.objects.filter(source=self.source).exists())

    def test_review_and_use_adjustment_in_exact_source_mapping(self):
        self.draft()
        receipt = self.say('Confirm reporting adjustment')
        self.assertEqual(receipt.status, 'Awaiting review', receipt.answer)
        row = FinanceAdjustment.objects.get(source=self.source)
        self.assertEqual(row.evidence_id, self.evidence['finance_adjustment'].pk)
        view = self.say(f'Show reporting adjustment #{row.pk}')
        self.assertIn('shared_opex · -10', view.answer)
        offer = self.say(f'Review reporting adjustment #{row.pk}')
        self.assertIn('Approve', offer.suggestions, offer.answer)
        self.say('Approve')
        confirm = self.say('Checked both amounts against the schedule.')
        self.assertIn('Confirm adjustment review', confirm.suggestions, confirm.answer)
        self.assertFalse(row.financereview_set.exists())
        decision = self.say('Confirm adjustment review')
        self.assertEqual(decision.status, 'Recorded', decision.answer)
        mapped = analysis.map_source(self.actor, self.case.pk, self.source.pk, [row.pk], rev(self.case))
        self.assertEqual(mapped.result['source_control']['difference'], '0.00')
        self.assertFalse(mapped.result['ledger_posted'])

    def test_revoked_adjustment_right_stops_confirmation(self):
        self.draft()
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.adjust').update(active=False)
        self.assertFalse(chat.current(self.c, self.state))
        denied = chat.handle(self.c, 'Confirm reporting adjustment', self.state, 'denied')
        self.assertEqual(denied.status, 'Access required')
        self.assertFalse(FinanceAdjustment.objects.filter(source=self.source).exists())

    def test_stale_confirmation_cannot_create_an_unseen_revision(self):
        self.draft()
        analysis.adjustment(self.actor, self.case.pk, self.source.pk, 'ADJ-1', 'additive',
                            [{'account': 'direct_cost', 'amount': '4'}], self.evidence['finance_adjustment'].pk,
                            'A newer correction.', rev(self.case))
        self.assertFalse(chat.current(self.c, self.state))
        new = chat.handle(self.c, 'Confirm reporting adjustment', self.state, 'stale')
        self.assertIn('Revises', new.answer)
        self.assertEqual(FinanceAdjustment.objects.filter(source=self.source).count(), 1)
