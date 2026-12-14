from types import SimpleNamespace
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


class BusinessUnitChat(TestCase):
    setUpTestData = classmethod(bu.BUStationTests.setUpTestData.__func__)
    start, settle = bu.BUStationTests.start, bu.BUStationTests.settle

    def test_source_review(self):
        self.start()
        self.settle()
        reply = exercise(self, self.work, self.f['preparer'], 'BU', 'Approve sources')
        self.assertIn('accepted', reply.answer)


class PayrollChat(TestCase):
    def test_review_reminder(self):
        f = payroll.configured()
        reply = exercise(self, f['work'], f['preparer'], 'payroll', 'Remind reviewer')
        self.assertIn('accepted', reply.answer)
        self.assertNotIn('E001', reply.answer)
