"""Real F33 records with separate PM and Finance chat principals."""
from types import SimpleNamespace

from django.test import TestCase

from apps.agents import chat_progress as chat
from apps.agents.chat_operations import _route
from apps.core.services import add_evidence
from apps.finance.models import ProgressPacket, RecognitionRecord, Invoice, CashReceipt
from tests.recognition_helpers import fixture, received


class ProgressChatTests(TestCase):
    def setUp(self):
        self.f = fixture()
        self.index = 0
        self.caller('actor')
        self.proof = str(self.f['evidence']['completion'].pk)
        self.decision = str(self.f['decision'].pk)
        self.opener = f"Show progress packet #{self.f['packet'].pk}"

    def caller(self, role):
        actor, case = self.f[role], self.f['case']
        self.c = SimpleNamespace(actor=actor, pk=actor.pk, case=case, case_id=case.pk,
                                 scope='project', persona='chidi')
        self.state = {}

    def say(self, *messages):
        for message in messages:
            self.index += 1
            active = 'progress' if self.state else ''
            self.assertEqual(_route(self.c, message, active, self.state, []), 'progress', message)
            reply = chat.handle(self.c, message, self.state, str(self.index), hint={'confirm': True})
            self.state = reply.state
        return reply

    def test_capture_attest_request_receive_review_without_posting(self):
        inbox = self.say('Start F33')
        self.assertIn(chat.CAPTURE, inbox.suggestions)
        price = self.f['packet'].payload['facts'][0]['evidence_id']
        proposal = self.say(chat.CAPTURE, 'chat-progress', '2026-10-01', '2026-10-31', 'Today',
                            'Milestone delivered.', 'Checked the register.', 'Project manager.',
                            f'completion #{self.proof} Delivered | price #{price} Signed price',
                            'Skip', 'Skip', 'Skip', 'Skip', self.proof)
        self.assertIn(chat.CONFIRM, proposal.suggestions, proposal.answer)
        self.assertEqual(ProgressPacket.objects.count(), 1)
        result = self.say(chat.CONFIRM)
        self.assertIn('Attest progress', result.suggestions, result.answer)
        packet = ProgressPacket.objects.get(reference='chat-progress')
        proposed = self.say('Attest progress', self.proof, 'Verified milestone.')
        self.assertIn(chat.CONFIRM, proposed.suggestions)
        self.assertFalse(RecognitionRecord.objects.exists())
        self.assertEqual(self.say(chat.CONFIRM).status, 'Attested')
        self.assertEqual(self.say('Request Finance review', self.proof, 'Please review.', chat.CONFIRM).status,
                         'Requested')
        self.caller('finance')
        result = self.say(f'Show progress packet #{packet.pk}', 'Receive progress packet', self.proof,
                          'Receipt acknowledged.', chat.CONFIRM)
        self.assertEqual(result.status, 'Received', result.answer)
        review = self.say('Mark reviewed', self.proof, 'Checked sources.', self.decision, chat.CONFIRM)
        self.assertEqual(review.status, 'Reviewed', review.answer)
        self.assertEqual(packet.records.count(), 4)
        record = packet.records.get(kind='review')
        self.assertFalse(record.payload['accounting_posted'])
        self.assertIsNone(record.payload['recognised_amount'])
        self.assertFalse(Invoice.objects.exists())
        self.assertFalse(CashReceipt.objects.exists())

    def test_stale_confirmation_and_cancel(self):
        self.say(self.opener, 'Attest progress', self.proof, 'I checked progress.', 'Cancel')
        self.assertFalse(RecognitionRecord.objects.exists())
        self.say(self.opener, 'Attest progress', self.proof, 'I checked progress.')
        add_evidence(self.c.actor, self.c.case_id, 'completion', 'Revised completion', 'synthetic:test')
        self.assertFalse(chat.current(self.c, self.state))
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertFalse(RecognitionRecord.objects.exists())

    def test_wrong_reviewer_blocked_and_finance_can_dispute(self):
        received(self.f)
        result = self.say(self.opener, 'Mark reviewed', self.proof, 'I am Finance.', self.decision)
        self.assertEqual(result.status, 'Check required')
        self.assertFalse(RecognitionRecord.objects.filter(kind='review').exists())
        self.caller('finance')
        result = self.say(self.opener, 'Dispute progress', self.proof, 'Dates conflict.', chat.CONFIRM)
        self.assertEqual(result.status, 'Disputed', result.answer)
