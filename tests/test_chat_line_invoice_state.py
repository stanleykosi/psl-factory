"""The real role-managed work item through review, internal issue, client delivery and cash."""
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from apps.agents import chat_lines as lines
from apps.finance import signed_billing
from apps.finance.models import InvoiceDelivery, InvoiceIssue, InvoiceReview, InvoiceSend
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from apps.workflows import factory
from tests import test_finance_lead_invoice_permissions as roles, test_psl_invoice_rules as rules
from tests.test_chat_lines import ask, conversation


@override_settings(**rules.EMAIL)
class InvoiceStations(roles.FinanceLeadInvoiceLine, TransactionTestCase):
    def setUp(self):
        super().setUp()
        data, coverage, self.lead = self.production()
        self.case = data['case']
        self.room = conversation(self.lead, self.case, 'chidi')
        self.work = self.drafted(self.start(self.lead, data, coverage, None, 'INV-CHAT-1'))

    def confirm(self, proposal, phrase):
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        self.assertIn(phrase, proposal.suggestions)
        self.assertTrue(lines.current(self.room, proposal.state), proposal.answer)
        reply = ask(self.room, phrase, proposal)
        self.assertNotIn('asking', reply.state, reply.answer)
        self.assertTrue(lines.current(self.room, reply.state), reply.answer)
        return reply

    def progress(self):
        reply = ask(self.room, f'Check progress on work #{self.work.pk}')
        self.assertEqual(reply.work_id, self.work.pk, reply.answer)
        self.assertTrue(lines.current(self.room, reply.state), reply.answer)
        return reply

    def test_review_and_separate_issue_then_exact_pdf_client_send_and_partial_cash(self):
        draft = self.progress()
        self.assertEqual(draft.state.get('invoice_target'), [self.work.invoice_id, None], draft.answer)
        self.assertIn('Show the review packet', draft.suggestions)
        self.assertNotIn('Download invoice PDF', draft.suggestions)
        self.assertNotIn('issue_id', ask(self.room, 'Download invoice PDF', draft).state)
        review = ask(self.room, 'Show the review packet', draft)
        self.assertIn('Billing stage', review.answer)
        self.assertIn('Client contact', review.answer)
        self.assertIn('Tax', review.answer)
        claimed = self.confirm(ask(self.room, 'Claim this review', review), 'Confirm claim')
        decision = ask(self.room, 'Approve; note: Checked the signed fee and stage against the agreement.', claimed)
        self.confirm(decision, 'Confirm approval')
        self.assertEqual(InvoiceReview.objects.get(invoice=self.work.invoice).verdict, 'approve')
        factory.run_until_wait(self.work.pk)
        self.assertFalse(InvoiceIssue.objects.exists())
        approved = self.progress()
        self.assertIn('Issue this invoice', approved.suggestions)
        request = ask(self.room, 'Issue this invoice', approved)
        self.assertIn('internal register', request.answer)
        self.assertIn('client copy', request.answer)
        ask(self.room, 'yes', request)
        self.assertFalse(InvoiceIssue.objects.exists())
        self.assertEqual(self.confirm(request, 'Confirm issue').status, 'Issue requested')
        factory.run_until_wait(self.work.pk)
        issued = InvoiceIssue.objects.get(invoice=self.work.invoice)
        self.assertTrue(InvoiceDelivery.objects.filter(invoice=self.work.invoice).exists())
        self.assertFalse(InvoiceSend.objects.exists())
        self.assertFalse(lines.current(self.room, draft.state))
        status = self.progress()
        self.assertIn(issued.number.number, status.answer)
        self.assertIn('No recorded send to the client', status.answer)
        self.assertNotIn('Verified', status.status)
        self.assertIn('Email this invoice', status.suggestions)
        for query in ('Did we send it?', 'Did we send this invoice?', 'Has the client paid this invoice?'):
            history = ask(self.room, query, status)
            self.assertEqual(history.state.get('flow'), 'track', history.answer)
            self.assertIn('No recorded send to the client', history.answer)
            self.assertNotIn('confirmation', history.state)
        self.assertIn('Record invoice payment', status.suggestions)
        pdf = ask(self.room, 'Download invoice PDF', status)
        self.assertEqual(pdf.state.get('issue_id'), issued.pk, pdf.answer)
        self.assertTrue(pdf.links[0]['download'])
        email = ask(self.room, 'Email this invoice', status)
        self.assertIn('Confirm invoice email', email.suggestions)
        self.assertFalse(InvoiceSend.objects.exists())
        delivery = ask(self.room, 'Record manual invoice send; how: By hand; sent to: Client office; '
                       'sent on: today; address: skip', status)
        self.confirm(delivery, 'Confirm manual send')
        delivered = self.progress()
        self.assertIn('Client office', delivered.answer)
        payment = ask(self.room, 'Record invoice payment; amount: 2000000; received on: today; '
                      'how: Bank transfer; bank reference: CHAT-FIRST', delivered)
        self.assertEqual(payment.state.get('issue_id'), issued.pk, payment.answer)
        self.confirm(ask(self.room, 'Skip', payment), 'Confirm invoice payment')
        part = self.progress()
        # A long-running journey can cross midnight in Lagos after issue.
        due = signed_billing.due(issued.invoice, issued)
        self.assertEqual(part.status, 'Overdue' if due and timezone.localdate() > due else 'Part paid', part.answer)
        self.assertEqual(part.metrics[-2]['value'], 'NGN 2,000,000.00')
        history = ask(self.room, 'Show invoice history', part)
        self.assertIn('NGN 2,000,000.00 allocated', history.answer)
        self.assertIn('Client office', history.answer)
        self.assertEqual(part.metrics[-1]['value'], 'NGN 4,237,000.00')
        self.assertNotIn('Request invoice correction', part.suggestions)
        final = ask(self.room, 'Record invoice payment; amount: 4237000; received on: today; '
                    'how: Bank transfer; bank reference: CHAT-FINAL', part)
        self.confirm(ask(self.room, 'Skip', final), 'Confirm invoice payment')
        paid = self.progress()
        self.assertEqual(paid.status, 'Paid', paid.answer)
        self.assertEqual(paid.metrics[-1]['value'], 'NGN 0.00')
        self.assertNotIn('Record invoice payment', paid.suggestions)
        history = ask(self.room, 'Show invoice history', paid)
        self.assertIn('NGN 4,237,000.00 allocated', history.answer)
        self.assertIn('NGN 2,000,000.00 allocated', history.answer)
        teams.revoke(self.setup, self.home.pk, StaffMembership.objects.get(user=self.lead, active=True).pk,
                     'Moved out of Finance for the test')
        self.room.actor = roles.fresh(self.lead)
        self.assertFalse(lines.current(self.room, part.state))
        self.assertFalse(lines.current(self.room, email.state))

    def test_follow_chain_without_sending_old_number_or_repeating_a_review(self):
        original = self.approve(self.lead, self.work)
        status = self.progress()
        self.assertEqual(status.state['invoice_target'], [original.invoice_id, original.pk])
        email = ask(self.room, 'Email this invoice', status)
        self.assertEqual(email.state.get('issue_id'), original.pk, email.answer)
        requested = ask(self.room, 'Request invoice correction; reason: Review signed terms again', status)
        self.confirm(requested, 'Confirm void request')
        pending = self.progress()
        self.assertIn('Approve invoice correction', pending.suggestions)
        correction = ask(self.room, 'Approve invoice correction; note: Checked signed terms; reason: Correct the date', pending)
        self.confirm(correction, 'Confirm correction approval')
        agreed = self.progress()
        self.assertIn('Apply approved void', agreed.suggestions)
        self.confirm(ask(self.room, 'Apply approved void', agreed), 'Confirm approved void')
        voided = self.progress()
        self.assertEqual(voided.status, 'Voided')
        self.assertNotIn('Download invoice PDF', voided.suggestions)
        replacement = ask(self.room, 'Prepare replacement invoice; reference: INV-CHAT-R1', voided)
        saved = self.confirm(replacement, 'Confirm replacement draft')
        self.assertFalse(lines.current(self.room, status.state))
        self.assertFalse(lines.current(self.room, email.state))
        self.assertNotIn('issue_id', ask(self.room, 'Download invoice PDF', status).state)
        ask(self.room, 'Confirm invoice email', email)
        self.assertFalse(InvoiceSend.objects.exists())
        current = self.progress()
        self.assertEqual(current.state['invoice_target'], [saved.state['draft_id'], None])
        self.assertIn('INV-CHAT-R1', current.answer)
        self.assertIn(original.number.number, current.answer)
        self.assertIn('Approve replacement invoice', current.suggestions)
        self.assertNotIn('Download invoice PDF', current.suggestions)
        self.assertNotIn('issue_id', ask(self.room, 'Download invoice PDF', current).state)
        redirect = ask(self.room, 'Send this invoice', current)
        self.assertIn('Approve replacement invoice', redirect.suggestions)
        self.assertNotIn('confirmation', redirect.state)
        review = ask(self.room, 'Approve replacement invoice; note: Checked signed stage; reason: Verified amount', redirect)
        self.assertEqual(review.state.get('issue_id'), original.pk, review.answer)
        self.confirm(review, 'Confirm replacement approval')
        approved = ask(self.room, f'Show invoice stations for work #{self.work.pk}')
        self.assertIn('Issue replacement invoice', approved.suggestions)
        self.assertNotIn('Approve replacement invoice', approved.suggestions)
        issued = self.confirm(ask(self.room, 'Issue replacement invoice', approved), 'Confirm replacement issue')
        self.assertFalse(lines.current(self.room, approved.state))
        panel = ask(self.room, f'Show the review packet for work #{self.work.pk}')
        self.assertEqual(panel.state.get('invoice_target'), [saved.state['draft_id'], issued.state['issue_id']], panel.answer)
        self.assertIn('No recorded send to the client', panel.answer)
        self.assertEqual(ask(self.room, 'Download invoice PDF', panel).state.get('issue_id'), issued.state['issue_id'])
        self.assertEqual(ask(self.room, 'Record invoice payment', panel).state.get('issue_id'), issued.state['issue_id'])
        self.assertFalse(InvoiceSend.objects.exists())
