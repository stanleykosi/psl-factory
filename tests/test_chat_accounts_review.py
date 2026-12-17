"""Management accounts use real station records and delivery receipts."""
from django.test import TestCase

from apps.agents import chat_accounting, chat_operations
from apps.workflows import factory
from . import test_accounts_stations as native
from .test_chat_accounting import ask
from .test_chat_lines import ask as line_turn, conversation


class AccountsJourney(TestCase):
    setUpTestData = classmethod(native.StationTests.setUpTestData.__func__)
    setUp = native.StationTests.setUp
    read = native.StationTests.read

    def turn(self, text):
        prior = getattr(self, 'prior', None)
        state = prior.state if prior else {}
        self.assertEqual(chat_operations._route(self.room, text, 'accounting' if prior else '', state, []),
                         'accounting', text)
        self.prior = ask(self.room, text, prior)
        self.assertTrue(chat_accounting.current(self.room, self.prior.state), self.prior.answer)
        return self.prior

    def save(self, request, *answers):
        proposal = self.turn(request)
        for answer in answers:
            proposal = self.turn(answer)
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        result = self.turn(proposal.suggestions[0])
        self.assertIn('Recorded ·', result.answer)

    def test_from_open_mapping_through_review_and_publication(self):
        self.room = conversation(self.a, self.c, 'chidi')
        start = self.turn(f'What is holding up the accounts for work #{self.work.pk}?')
        self.assertIn('Send accounts for review', start.suggestions)
        self.save('Send accounts for review')
        self.save('Check reporting adjustments')
        self.save('Save accounts notes', 'I checked the mapped figures.')
        self.save('Prepare the balance sheet', 'Cash = 500', 'Payables = 100', 'Equity = 400')
        self.assertEqual(self.read()['balance']['difference'], '0')
        self.save('Record the approved budget', 'BUD-CHAT', 'Complete', 'Finance Lead approval, 3 Nov', native.BUDGET)
        self.save('Break down client income', 'Kano Agro = 1000')
        held = self.turn('Publish the reviewed accounts')
        self.assertNotIn('confirmation', held.state)
        self.assertIsNone(self.read()['records']['publish'])
        step = line_turn(self.room, f'Show the review packet for work #{self.work.pk}')
        self.assertIn('Claim this review', step.suggestions, step.answer)
        for text in ('Claim this review', 'Confirm claim', 'Approve', 'Option 1',
                     'Verified the exact output against supporting records.', 'Confirm approval'):
            step = line_turn(self.room, text, step)
        self.assertEqual(step.work_id, self.work.pk, step.answer)
        factory.run_until_wait(self.work.pk)
        self.save('Publish the reviewed accounts')
        factory.run_until_wait(self.work.pk)
        self.work.refresh_from_db()
        self.assertEqual(self.work.status, 'verified', self.work.finding)
        self.assertIn('recipient receipts', self.turn(f'Check accounting work #{self.work.pk}').answer)
