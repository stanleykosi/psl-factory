"""F28 chat turns against native reconciliation and immutable source lineage."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from apps.agents import chat_usage as chat
from apps.agents.chat_operations import _route
from apps.agents.upload_views import upload_file
from django.core.files.uploadedfile import SimpleUploadedFile
from apps.finance.models import (BillingUsage, Invoice, UsageIntakeAcceptance, UsageIntakeReceipt,
                                 UsageIntakeSource, UsageIntakeWithdrawal)
from apps.identity.models import Grant
from tests.billing_helpers import evidence
from tests.usage_intake_helpers import correction, fixture


class UsageChatTests(TestCase):
    def setUp(self):
        self.a, self.case, _, self.source, self.controls = fixture()
        self.c = SimpleNamespace(pk=1, actor=self.a, case=self.case, case_id=self.case.pk,
                                 scope='project', persona='chidi')
        self.state = {}
        self.index = 0

    def supply(self, source, controls):
        evidence(self.a, self.case, 'usage_intake_source', json.dumps(source))
        evidence(self.a, self.case, 'usage_intake_controls', json.dumps(controls))

    def say(self, *messages):
        for message in messages:
            self.index += 1
            active = 'usage' if self.state else ''
            self.assertEqual(_route(self.c, message, active, self.state, []), 'usage', message)
            reply = chat.handle(self.c, message, self.state, str(self.index), hint={'confirm': True})
            self.state = reply.state
        return reply

    def propose(self, delivery, action=chat.RECEIVE):
        return self.say(action, 'Option 1', 'Option 1', delivery)

    def test_start_receive_retry_redelivery_and_accept_exact_partitions(self):
        self.supply(self.source, self.controls)
        self.assertIn(chat.RECEIVE, self.say('Start F28').suggestions)
        self.assertIn(chat.RECEIVE, self.say('Client usage intake').suggestions)
        self.assertIn(chat.CONFIRM, self.propose('delivery-1').suggestions)
        self.assertFalse(UsageIntakeReceipt.objects.exists())
        received = self.say(chat.CONFIRM)
        self.assertIn(chat.ACCEPT, received.suggestions, received.answer)
        first = UsageIntakeReceipt.objects.get()
        self.assertIn(f'Receipt #{first.pk}', self.propose('delivery-1').answer)
        self.assertEqual(UsageIntakeReceipt.objects.count(), 1)
        self.assertIn(f'Receipt #{first.pk}', self.say(chat.LOOKUP, first.operation_key).answer)
        self.propose('delivery-2')
        self.assertIn('redelivery', self.say(chat.CONFIRM).answer)
        self.assertEqual(UsageIntakeReceipt.objects.get(duplicate_of=first).source_id, first.source_id)
        self.assertEqual(UsageIntakeSource.objects.count(), 1)
        self.assertIn(chat.CONFIRM, self.say(chat.ACCEPT).suggestions)
        self.assertFalse(BillingUsage.objects.exists())
        accepted = self.say(chat.CONFIRM)
        self.assertEqual(accepted.status, 'Accepted', accepted.answer)
        self.assertEqual(UsageIntakeAcceptance.objects.get().receipt_id, first.pk)
        self.assertEqual(BillingUsage.objects.count(), 2)
        self.assertFalse(Invoice.objects.exists())

    def test_held_investigation_correction_and_withdrawal(self):
        self.controls['totals'][0]['quantity'] = '31'
        self.supply(self.source, self.controls)
        self.propose('bad-controls')
        held = self.say(chat.CONFIRM)
        self.assertIn('control total mismatch', held.answer)
        self.assertNotIn(chat.ACCEPT, held.suggestions)
        self.assertIn('Investigation #', self.say(chat.INVESTIGATE, chat.CONFIRM).answer)
        first = UsageIntakeSource.objects.get()
        self.supply(*correction(self.source, self.controls))
        self.say(f'Show usage source #{first.pk}')
        self.propose('corrected', chat.CORRECT)
        self.assertIn(chat.ACCEPT, self.say(chat.CONFIRM).suggestions)
        replacement = UsageIntakeSource.objects.get(predecessor=first)
        evidence(self.a, self.case, 'usage_intake_withdrawal', 'Data withdrew the latest corrected source.')
        held = self.say(f'Show usage source #{replacement.pk}', chat.WITHDRAW, 'Option 1',
                        'Data requested withdrawal.', chat.CONFIRM)
        self.assertEqual(held.status, 'Held', held.answer)
        self.assertEqual(UsageIntakeWithdrawal.objects.get().source, replacement)
        self.assertFalse(BillingUsage.objects.exists())

    def test_stale_cancelled_and_revoked_capture(self):
        self.supply(self.source, self.controls)
        self.propose('cancelled')
        self.say('Cancel')
        self.propose('stale')
        evidence(self.a, self.case, 'usage_intake_withdrawal', 'A later record.')
        self.assertFalse(chat.current(self.c, self.state))
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.propose('revoked')
        Grant.objects.filter(case=self.case, user=self.a, action=chat.CAPTURE).update(active=False)
        self.assertEqual(self.say(chat.CONFIRM).status, 'Check required')
        self.assertFalse(UsageIntakeReceipt.objects.exists())

    def test_private_usage_upload_is_only_saved_after_confirmation(self):
        data = json.dumps(dict(source=self.source, controls=self.controls)).encode()
        with patch('adapters.case_uploads.put'):
            upload = upload_file(self.a, self.case, SimpleUploadedFile('usage.txt', data))
        prompt = self.say(chat.RECEIVE)
        self.assertEqual(str(prompt.upload_case_id), str(self.case.pk))
        self.assertEqual(_route(self.c, 'Attached', 'usage', self.state, [upload.pk]), 'usage')
        with patch('adapters.case_uploads.read', return_value=data):
            response = chat.handle(self.c, 'Attached', dict(self.state, attachments=[upload.pk]), 'file-turn',
                                   hint={'attached': True})
            self.state = response.state
            proposed = self.say('upload-1')
            self.assertIn(chat.CONFIRM, proposed.suggestions, proposed.answer)
            self.assertFalse(self.case.evidence.filter(kind='usage_intake_source').exists())
            reply = self.say(chat.CONFIRM)
        self.assertEqual(reply.status, 'Reconciled', reply.answer)
        self.assertEqual(UsageIntakeReceipt.objects.count(), 1)
        self.assertEqual(self.case.evidence.filter(kind='usage_intake_source').count(), 1)
