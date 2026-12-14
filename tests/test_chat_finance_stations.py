from copy import deepcopy
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from apps.identity.models import Grant
from apps.policy.bu_validators import SOURCE
from tests.bu_helpers import policy
from . import test_bu_stations as bu, test_payroll_stations as payroll
from apps.agents import chat_finance_stations as chat
from django.test import TestCase


def exercise(test, work, actor, kind, action):
    c = SimpleNamespace(case=work.case, case_id=work.case_id, actor=actor, persona='chidi', scope='project')
    card = chat.handle(c, f'Show {kind} stations for work #{work.pk}', {}, 'one')
    test.assertEqual(card.status, 'Checked', card.answer)
    offer = chat.handle(c, action, card.state, 'two')
    test.assertIn(chat.CONFIRM, offer.suggestions)
    test.assertTrue(chat.current(c, offer.state))
    changed = chat.handle(c, chat.CONFIRM, dict(offer.state, pin='invalid'), 'three')
    test.assertIn('changed', changed.answer)
    return chat.handle(c, chat.CONFIRM, offer.state, 'four')


def complete(test, work, actor, kind, action):
    c = SimpleNamespace(case=work.case, case_id=work.case_id, actor=actor, persona='chidi', scope='project')
    state = {}
    for text in (f'Show {kind} stations for work #{work.pk}', action, chat.CONFIRM):
        test.assertTrue(chat.matches(text, state), text)
        reply = chat.handle(c, text, state, text)
        state = reply.state
        if text == action:
            test.assertIn(chat.CONFIRM, reply.suggestions, reply.answer)
        if kind == 'payroll':
            test.assertNotIn('E001', reply.answer)
    test.assertIn('accepted', reply.answer, reply.answer)
    return reply


class BusinessUnitChat(TestCase):
    setUpTestData = classmethod(bu.BUStationTests.setUpTestData.__func__)
    start, settle = bu.BUStationTests.start, bu.BUStationTests.settle

    def test_source_review(self):
        self.start()
        self.settle()
        reply = exercise(self, self.work, self.f['preparer'], 'BU', 'Approve sources')
        self.assertIn('accepted', reply.answer)


    def test_rework_independent_review_publication_and_receipt(self):
        preparer = self.f['preparer']
        reviewer = get_user_model().objects.create_user('bu-chat-reviewer')
        for action in ('case.read', 'factory.read', 'bu.read', 'bu.private.read', 'finance.calculate', 'bu.review', 'evidence.add'):
            Grant.objects.get_or_create(case=self.f['case'], user=reviewer, action=action)
        source = deepcopy(self.f['bu_config']['source'])
        source.update(from_period='2026-10', to_period='2026-10', currency='NGN', company_comparison='finance_allocation_required',
                      reader_ids=sorted([preparer.pk, reviewer.pk]))
        policy(self.f, SOURCE, source)
        self.start()
        self.settle()

        def act(action, actor=preparer):
            return complete(self, self.work, actor, 'BU', action)

        approved = act('Approve sources')
        if 'Calculate totals' in approved.answer:
            act('Calculate totals')
        self.settle()
        returned = act('Return review: Check alpha.')
        self.assertIn('Check alpha.', returned.answer)
        act('Send back: Confirmed the same figures.')
        self.settle()
        act('Approve review')
        self.settle()
        act('Hold comparison')
        chart = act('Save chart points: Alpha is the only unit.')
        self.assertNotIn('Approve report', chart.answer)
        act('Return report: Add the amount.', reviewer)
        chart = act('Save chart points: Alpha accounts for NGN -1,000.')
        self.assertNotIn('Publish report', chart.answer)
        act('Approve report', reviewer)
        act('Publish report')
        self.settle()
        receipt = act('Acknowledge receipt', self.f['manager'])
        self.assertIn('Your receipt is recorded', receipt.answer)
        self.assertEqual(receipt.suggestions, ['Check progress'])
        self.settle()
        self.assertEqual(self.work.status, 'verified')
        change = act('Request scope change: business_unit | leave | 2027-01-01 | Gamma')
        self.assertIn('Scope change requested', change.answer)


class PayrollChat(TestCase):
    settle = payroll.PayrollStationTests.settle

    def test_handoffs_reviews_publication_receipt_and_staff_costs(self):
        f = payroll.configured()
        work = f['work']

        def act(role, action):
            return complete(self, work, f[role], 'payroll', action)

        reviewer = SimpleNamespace(case=work.case, case_id=work.case_id, actor=f['reviewer'], persona='chidi', scope='project')
        waiting = chat.handle(reviewer, f'Show payroll stations for work #{work.pk}', {}, 'open')
        self.assertNotIn('Approve review', waiting.answer)
        blocked = chat.handle(reviewer, 'Approve review', waiting.state, 'early')
        self.assertNotIn(chat.CONFIRM, blocked.suggestions)
        act('preparer', 'Hand over combined files')
        ready = chat.handle(reviewer, 'Check progress', waiting.state, 'refresh')
        self.assertIn('Approve review', ready.suggestions)
        for _ in range(2):
            act('reviewer', 'Approve review')
            self.settle(work)
        matched = act('preparer', 'Hand over match')
        self.assertIn('2 matched', matched.answer)
        for _ in range(2):
            act('reviewer', 'Approve review')
            self.settle(work)
        published = act('preparer', 'Publish totals')
        self.assertIn('250.00', published.answer)
        self.settle(work)
        receipt = act('manager', 'Acknowledge receipt')
        self.assertIn('Your receipt is recorded', receipt.answer)
        self.assertNotIn('HR match', receipt.answer)
        self.assertEqual(receipt.suggestions, ['Check progress'])
        self.settle(work)
        self.assertEqual(work.status, 'verified')
        costs = act('lead', 'Use approved totals')
        self.assertNotIn('250.00', costs.answer)
        self.assertIn('Cost pool pending', costs.answer)
        self.assertIn('Cost pool saved', act('lead', 'Save cost pool: 6000000').answer)

    def test_review_reminder(self):
        f = payroll.configured()
        reply = exercise(self, f['work'], f['preparer'], 'payroll', 'Remind reviewer')
        self.assertIn('accepted', reply.answer)
        self.assertNotIn('E001', reply.answer)
