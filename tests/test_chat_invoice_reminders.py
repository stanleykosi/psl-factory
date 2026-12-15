"""PostgreSQL reminder journeys through Chidi with real Finance controls and an isolated test mailbox."""
from datetime import timedelta
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase, SimpleTestCase
from django.utils import timezone

from apps.agents import assistant, chat_invoice_reminders as chat, chat_lines as lines
from apps.core.client_contacts import save as save_contact
from apps.core.services import add_evidence
from apps.finance import reminders
from apps.finance.reminder_models import (
    PaymentReminderDispatch, PaymentReminderDraft, PaymentReminderMailboxMessage, PaymentReminderReceipt,
)
from apps.identity.models import Grant
from tests import settlement_helpers as settlement, test_design_reminders_staff as native
from tests.helpers import admit_department, rev
from tests.test_chat_lines import ask, conversation
from tests.upload_helpers import pdf_data, stored_upload


class ReminderRouting(SimpleTestCase):
    def test_reminders_are_separate_from_invoice_emails_and_payments(self):
        chidi = SimpleNamespace(persona='chidi')
        for op, text in chat.PROMPTS.items():
            with self.subTest(op=op):
                self.assertEqual(lines.intent(chidi, text, {}), 'billing')
                self.assertEqual(chat.command(text.lower()), op)
                self.assertNotEqual(lines.intent(SimpleNamespace(persona='tola'), text, {}), 'billing')
        for prompt in ('Email this invoice', 'Record invoice payment', 'Check invoice status',
                       'Remind me tomorrow', 'Check QuickBooks reminders'):
            self.assertFalse(chat.command(prompt.lower()))


class ReminderChat(TestCase):
    setUpTestData = classmethod(native.PaymentReminderTests.setUpTestData.__func__)
    activate_delivery = native.PaymentReminderTests.activate_delivery

    def setUp(self):
        self.room = conversation(self.actor, self.case, 'chidi')
        self.ref = self.issue.invoice.reference

    def confirm(self, proposal, phrase, *, room=None):
        room = room or self.room
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        self.assertIn(phrase, proposal.suggestions)
        self.assertTrue(lines.current(room, proposal.state), proposal.answer)
        reply = ask(room, phrase, proposal)
        self.assertEqual(reply.state.get('flow'), 'billing_receipt', reply.answer)
        self.assertTrue(lines.current(room, reply.state), reply.answer)
        return reply

    def test_reminder_accepts_the_work_alias_and_presents_the_registered_number(self):
        number = self.issue.number.number
        self.assertNotEqual(number, self.ref)
        for entry in (self.ref, number):
            proposal = ask(self.room, f'Draft payment reminder {entry}; subject: Follow up; message: Please check.')
            proposal = ask(self.room, 'No attachment', proposal)
            self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
            self.assertIn(number, proposal.answer)
            self.assertNotIn(self.ref, proposal.answer)
        self.assertFalse(PaymentReminderDraft.objects.exists())

    def draft(self, *, pdf=False):
        prompt = ask(self.room, f'Draft payment reminder {self.ref}; subject: October statement; message: Please check the invoice.')
        self.assertEqual(prompt.upload_case_id, str(self.case.pk), prompt.answer)
        if pdf:
            upload = stored_upload(self, self.case, self.actor, 'correct.pdf', pdf_data())
            self.assertTrue(lines.current(self.room, prompt.state))
            proposal = ask(self.room, 'Confirm checked reminder PDF', prompt, files=[upload.pk])
            self.assertIn('correct.pdf', proposal.answer)
            self.assertTrue(lines.needs_worker(self.room, 'Confirm checked reminder PDF', proposal.state))
            self.assertFalse(PaymentReminderDraft.objects.exists())
            return self.confirm(proposal, 'Confirm checked reminder PDF')
        proposal = ask(self.room, 'No attachment', prompt)
        self.assertIn('October statement', proposal.answer)
        self.assertIn('Please check the invoice.', proposal.answer)
        self.assertIn('billing@example.invalid', proposal.answer)
        return self.confirm(proposal, 'Confirm reminder draft')

    def release(self, saved):
        proposal = ask(self.room, 'Release payment reminder', saved)
        self.assertIn('billing@example.invalid', proposal.answer)
        self.assertFalse(PaymentReminderDispatch.objects.exists())
        return self.confirm(proposal, 'Confirm reminder release')

    def evidence(self, *, delivered=True, correct=True):
        dispatch = PaymentReminderDispatch.objects.get()
        body = dict(operation=str(dispatch.operation_key), draft_sha256=dispatch.draft.sha256,
                    recipient=self.contact.email if correct else 'other@example.invalid',
                    reference='proof-ref', delivered=delivered)
        return add_evidence(self.actor, self.case.pk, 'payment_reminder_receipt', json.dumps(body),
                            'synthetic:channel', rev(self.case))

    def test_balances_count_only_confirmed_delivery_and_invalidate_the_old_answer(self):
        from apps.agents import chat_payment_overview
        from apps.core.models import Case

        scope = Case.objects.filter(pk=self.case.pk)
        self.activate_delivery('manual_evidence')
        released = self.release(self.draft())
        before = chat_payment_overview.reply(self.room, scope, 'what s overdue', {})
        self.assertIn(self.issue.number.number, before.answer)
        self.assertIn('Test delivery confirmations · 0', before.answer)
        self.assertNotIn('last confirmed', before.answer)
        self.evidence()
        prompt = ask(self.room, 'Record reminder delivery; outcome: Delivered; reference: proof-ref', released)
        self.confirm(ask(self.room, 'Option 1', prompt), 'Confirm reminder outcome')
        self.assertFalse(chat_payment_overview.current(self.room, scope, before.state))
        after = chat_payment_overview.reply(self.room, scope, 'who should we chase first', {})
        self.assertIn('Test delivery confirmations · 1 · last confirmed', after.answer)
        self.assertIn('Draft payment reminder ' + self.issue.number.number, after.suggestions)
        self.assertNotIn('billing@example.invalid', after.answer)
        self.assertNotIn('proof-ref', after.answer)

    def test_manual_reservation_never_means_delivered_and_needs_exact_receipt(self):
        self.activate_delivery('manual_evidence')
        saved = self.draft()
        self.assertEqual(saved.status, 'Draft saved', saved.answer)
        self.assertIn('Release payment reminder', saved.suggestions)
        override = ask(self.room, 'Release payment reminder to someone@example.invalid', saved)
        self.assertEqual(override.status, 'On hold')
        self.assertNotIn('someone@example.invalid', override.answer)
        proposal = ask(self.room, 'Release payment reminder', saved)
        self.assertEqual(ask(self.room, 'yes', proposal).state.get('asking'), 'confirm')
        self.assertFalse(PaymentReminderDispatch.objects.exists())
        released = self.confirm(proposal, 'Confirm reminder release')
        self.assertEqual(released.status, 'Delivery unconfirmed', released.answer)
        self.assertIn('No email was sent', released.answer)
        self.assertNotIn('Release payment reminder', released.suggestions)
        self.assertFalse(lines.current(self.room, proposal.state))
        ask(self.room, 'Confirm reminder release', proposal)
        self.assertEqual(PaymentReminderDispatch.objects.count(), 1)
        self.assertFalse(PaymentReminderReceipt.objects.exists())
        self.evidence(correct=False)
        request = 'Record reminder delivery; outcome: Delivered; reference: proof-ref'
        wrong = ask(self.room, request, released)
        wrong = ask(self.room, 'Option 1', wrong)
        result = self.confirm(wrong, 'Confirm reminder outcome')
        self.assertEqual(result.status, 'On hold')
        self.assertFalse(PaymentReminderReceipt.objects.exists())
        valid = self.evidence()
        # A newly saved draft must not hide or replace the previous delivery awaiting evidence.
        reminders.draft(self.actor, self.case.pk, self.issue.pk, 'Next reminder', 'Different draft', rev(self.case))
        blocked = ask(self.room, 'Release payment reminder', released)
        self.assertNotIn('Release payment reminder', blocked.suggestions)
        correct = ask(self.room, request, blocked)
        correct = ask(self.room, 'Option 1', correct)
        verified = self.confirm(correct, 'Confirm reminder outcome')
        self.assertIn('Reminder v1 · Delivery confirmed · proof-ref', verified.answer)
        self.assertIn('Draft v2 · Next reminder', verified.answer)
        receipt = PaymentReminderReceipt.objects.get()
        self.assertTrue(receipt.delivered)
        self.assertEqual(receipt.evidence_id, valid.pk)
        self.assertEqual(receipt.dispatch.draft.number, 1)
        self.assertEqual(PaymentReminderDispatch.objects.count(), 1)
        self.assertFalse(PaymentReminderMailboxMessage.objects.exists())

    def test_exact_checked_pdf_scheduling_and_recovery_after_mailbox_commit(self):
        self.activate_delivery('synthetic_mailbox', schedule_days_ahead=2, attachment_required=True)
        saved = self.draft(pdf=True)
        self.assertIn('Schedule payment reminder', saved.suggestions, saved.answer)
        later = (timezone.now() + timedelta(minutes=30)).replace(microsecond=0)
        schedule = ask(self.room, 'Schedule payment reminder; scheduled for: ' + later.isoformat(), saved)
        planned = self.confirm(schedule, 'Confirm reminder schedule')
        self.assertIn('Scheduled for', planned.status)
        dispatch = PaymentReminderDispatch.objects.get()
        self.assertEqual(dispatch.scheduled_for, later)
        check = ask(self.room, 'Check reminder mailbox', planned)
        before = self.confirm(check, 'Confirm mailbox check')
        self.assertNotIn('Delivery confirmed', before.status)
        self.assertFalse(PaymentReminderMailboxMessage.objects.exists())
        self.assertFalse(PaymentReminderReceipt.objects.exists())
        with patch('apps.finance.reminders.timezone.now', return_value=later + timedelta(seconds=1)):
            reminders.deliver_to_mailbox(dispatch.pk)
        self.assertFalse(PaymentReminderReceipt.objects.exists())
        too_late = ask(self.room, 'Cancel reminder schedule', planned)
        self.assertEqual(too_late.status, 'On hold')
        self.assertNotIn('Cancel reminder schedule', too_late.suggestions)
        check = ask(self.room, 'Check reminder mailbox', too_late)
        verified = self.confirm(check, 'Confirm mailbox check')
        self.assertEqual(verified.status, 'Delivery confirmed', verified.answer)
        ask(self.room, 'Confirm mailbox check', check)
        self.assertEqual(PaymentReminderMailboxMessage.objects.count(), 1)
        self.assertEqual(PaymentReminderReceipt.objects.count(), 1)
        self.assertEqual(PaymentReminderDispatch.objects.count(), 1)

    def test_set_aside_and_cancel_leave_the_original_history(self):
        self.activate_delivery('synthetic_mailbox', schedule_days_ahead=2)
        saved = self.draft()
        proposal = ask(self.room, 'Set aside reminder; reason: Waiting on new information', saved)
        closed = self.confirm(proposal, 'Confirm setting aside')
        self.assertEqual(closed.status, 'Draft set aside')
        self.assertFalse(PaymentReminderDispatch.objects.exists())
        new = self.draft()
        proposed = ask(self.room, 'Schedule payment reminder', new)
        self.assertEqual(proposed.state['asking'], 'schedule_at', proposed.answer)
        when = timezone.now() + timedelta(hours=1)
        scheduled = self.confirm(ask(self.room, when.isoformat(), proposed), 'Confirm reminder schedule')
        cancel = ask(self.room, 'Cancel reminder schedule', scheduled)
        stopped = self.confirm(cancel, 'Confirm reminder cancellation')
        self.assertEqual(stopped.status, 'Schedule cancelled', stopped.answer)
        self.assertFalse(PaymentReminderReceipt.objects.get().delivered)
        self.assertFalse(PaymentReminderMailboxMessage.objects.exists())
        self.assertEqual(PaymentReminderDraft.objects.count(), 2)

    def test_new_cash_allocation_invalidates_the_reminder_and_its_saved_amount(self):
        self.activate_delivery('manual_evidence')
        send = ask(self.room, 'Release payment reminder', self.draft())
        proofs = {kind: self.case.evidence.get(kind=kind) for kind in ('cash_allocation', 'cash_correction')}
        payment, lot = settlement.receipt(self.actor, self.case, amount='2.00', ref='incoming-payment')
        settlement.assign(self.actor, self.case, payment, self.issue.invoice.preparation.coverage, proofs)
        settlement.allocate(self.actor, self.case, lot, self.issue, '2.00', proofs)
        self.assertFalse(lines.current(self.room, send.state))
        result = ask(self.room, 'Confirm reminder release', send)
        self.assertEqual(result.status, 'On hold', result.answer)
        self.assertNotIn('Release payment reminder', result.suggestions)
        self.assertFalse(PaymentReminderDispatch.objects.exists())

    def test_stale_recipient_and_lost_access_prevent_release(self):
        self.activate_delivery('manual_evidence')
        saved = self.draft()
        send = ask(self.room, 'Release payment reminder', saved)
        save_contact(self.actor, self.case, 'billing', {
            'revision': rev(self.case), 'evidence': self.policy, 'customer': self.contact.customer,
            'client_name': 'Synthetic client', 'name': 'New contact', 'email': 'new@example.invalid', 'role': 'Billing'})
        self.assertFalse(lines.current(self.room, send.state))
        result = ask(self.room, 'Confirm reminder release', send)
        self.assertEqual(result.status, 'On hold', result.answer)
        self.assertNotIn('Release payment reminder', result.suggestions)
        self.assertFalse(PaymentReminderDispatch.objects.exists())
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.reminder.read').update(active=False)
        self.assertFalse(lines.current(self.room, saved.state))
        self.assertFalse(lines.current(self.room, result.state))

    def test_only_the_configured_recorder_can_record_a_negative_outcome(self):
        reviewer = get_user_model().objects.create_user('sample-reminder-recorder')
        Grant.objects.bulk_create([Grant(case=self.case, user=reviewer, action=name) for name in
                                   ['case.read', 'finance.read', 'agent.extract', 'finance.reminder.read', 'finance.reminder.confirm']])
        self.activate_delivery('manual_evidence', receipt_recorder_ids=[reviewer.pk])
        pending = self.release(self.draft())
        proof = self.evidence(delivered=False)
        self.assertNotIn('Record reminder delivery', pending.suggestions)
        refused = ask(self.room, 'Record reminder delivery', pending)
        self.assertEqual(refused.status, 'On hold')
        self.assertFalse(PaymentReminderReceipt.objects.exists())
        room = conversation(reviewer, self.case, 'chidi')
        outcome = ask(room, f'Record reminder delivery for {self.ref}')
        outcome = ask(room, 'Confirmed undelivered', outcome)
        outcome = ask(room, 'proof-ref', outcome)
        proposal = ask(room, 'Option 1', outcome)
        result = self.confirm(proposal, 'Confirm reminder outcome', room=room)
        self.assertEqual(result.status, 'Not delivered', result.answer)
        receipt = PaymentReminderReceipt.objects.get()
        self.assertEqual((receipt.actor_id, receipt.evidence_id, receipt.delivered), (reviewer.pk, proof.pk, False))

    def test_staff_read_does_not_grant_preparation_or_release(self):
        lead, _ = admit_department(self.actor, self.case, 'finance-lead')
        room = conversation(lead, self.case, 'chidi')
        self.activate_delivery('manual_evidence')
        self.draft()
        info = assistant.reserve(lead, room.pk, uuid4(), f'Check payment reminder {self.ref}')
        self.assertEqual(info.operation['tool'], 'lines')
        self.assertIn('billing@example.invalid', info.answer)
        self.assertNotIn('Release payment reminder', info.operation['result']['suggestions'])
        self.assertNotIn('Set aside reminder', info.operation['result']['suggestions'])
        refused = assistant.reserve(lead, room.pk, uuid4(), 'Draft payment reminder')
        self.assertEqual(refused.operation['result']['status'], 'On hold')
        self.assertFalse(PaymentReminderDispatch.objects.exists())
