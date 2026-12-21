"""PostgreSQL through reviewed usage, signed SOW, Finance review and chat. Only external adapters are faked."""
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.core import mail
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.http import Http404
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.agents import assistant, chat_line_billing as billing, chat_lines as lines, chat_operations
from apps.agents.upload_views import upload_file
from apps.core.models import ClientContactRevision
from apps.finance import cash, corrections, invoice_sends
from apps.finance.models import (
    CashAllocation, CashAssignment, CashReceipt, CashVerification, FinancialCorrectionReview,
    InvoiceCorrection, InvoiceDelivery, InvoiceIssue, InvoiceNumber, InvoiceSend,
)
from apps.identity.models import Grant
from tests import test_finance_usage_start as usage, test_psl_invoice_rules as rules
from tests.billing_helpers import evidence, policy
from tests.helpers import admit_department, rev
from tests.test_chat_lines import ask, conversation
from tests.test_invoicing_flow import SignedSow


class BillingRouting(SimpleTestCase):
    def test_only_explicit_signed_billing_commands(self):
        room = SimpleNamespace(persona='chidi')
        for request, intent in (
                ('What are the billing stages?', 'billing'), ('Check invoice PSL-INV-2026-0001', 'billing'),
                ('What happened to INV 0001?', 'billing'), ("Open Harbourline's first invoice.", 'billing'),
                ('Show me invoice P S L I N V two zero two six zero zero zero one', 'billing'),
                ('Email this invoice', 'billing'), ('Download invoice PDF', 'billing'),
                ('Show usage invoices', 'billing'), ('Check usage invoice PSL-INV-2026-0002', 'billing'),
                ('Prepare a usage invoice', 'start'),
                ('Prepare replacement invoice', 'billing'), ('Apply approved void', 'billing'),
                ('Record invoice payment', 'billing'), ('Reconcile invoice email', 'billing'),
                ('The client underpaid', 'billing'), ('Review short payment', 'billing'),
                ('Prepare an invoice from a signed SOW', 'start'), ('Review my invoices', 'status'),
                ('Record a payment for SAMPLE-BANK-INVOICE', 'payment'), ('Verify a payment', 'payment'),
                ('Apply this payment', 'payment'), ('Read QuickBooks invoices', '')):
            with self.subTest(request=request):
                self.assertEqual(lines.intent(room, request, {}), intent)
        self.assertNotEqual(lines.intent(SimpleNamespace(persona='tola'), 'Download invoice PDF', {}), 'billing')
        from apps.agents.chat_invoice_lookup import question
        self.assertEqual(question('what happened to inv 0001'), {'suffix': '0001'})
        self.assertEqual(question('show me invoice p s l i n v two zero two six oh zero oh one'),
                         {'number': 'PSL-INV-2026-0001'})
        for phrase in ('send inv 0001', 'approve invoice 0001', 'show invoice for approval',
                       'open my invoice for payment', 'show invoice for quickbooks', 'inv 0001 and inv 0002'):
            self.assertFalse(question(phrase))


@override_settings(**rules.EMAIL)
class SignedBillingChat(SignedSow, TransactionTestCase):
    # Share the native project's real intake, approved SOW, policy and factory issuance fixture.
    adopt = rules.PslInvoiceRulesTests.adopt
    ready = rules.PslInvoiceRulesTests.ready
    one_finance_lead = rules.PslInvoiceRulesTests.one_finance_lead
    organisation = rules.PslInvoiceRulesTests.organisation
    person = rules.PslInvoiceRulesTests.person
    command = rules.PslInvoiceRulesTests.command
    approve = rules.PslInvoiceRulesTests.approve
    prepare = rules.PslInvoiceRulesTests.prepare

    def setUp(self):
        today = timezone.localdate()
        data, coverage = self.ready(today + timedelta(days=7 - today.weekday()))
        self.lead, self.case = data['actor'], data['case']
        self.member = self.person(data, 'finance-member', rules.MEMBER_ACTIONS)
        self.organisation(self.case.tenant)
        self.command()
        self.issue = self.approve(self.lead, self.prepare(self.member, data, coverage, None, 'INV-SIGNING'))
        self.number = self.issue.number.number
        self.room = conversation(self.lead, self.case, 'chidi')
        self.staff = conversation(self.member, self.case, 'chidi')

    def confirm(self, proposal, phrase, *, room=None):
        room = room or self.room
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        self.assertIn(phrase, proposal.suggestions)
        self.assertTrue(lines.current(room, proposal.state), proposal.answer)
        reply = ask(room, phrase, proposal)
        self.assertEqual(reply.state.get('flow'), 'billing_receipt', reply.answer)
        self.assertTrue(lines.current(room, reply.state), reply.answer)
        return reply

    def test_project_stages_protected_pdf_send_copy_and_revocation(self):
        stages = ask(self.staff, 'Show billing stages')
        self.assertIn(self.number, stages.answer)
        self.assertIn('UAT passed', stages.answer)
        self.assertEqual(stages.metrics[0]['value'], 'NGN 20,790,000.00')
        self.assertTrue(lines.current(self.staff, stages.state))
        status = ask(self.room, f'Check invoice {self.number}')
        self.assertIn('no recorded send', status.answer)
        self.assertIn('Due ', status.answer)
        self.assertIn('Issued ', status.answer)
        self.assertTrue(any(link['download'] for link in status.links))
        customer = self.issue.invoice.preparation.coverage.customer.replace('-', ' ')
        suffix = self.number.split('-')[-1]
        for lookup in (f'What happened to INV {suffix}?', f"Open {customer}’s first invoice.",
                       f'Show me the latest invoice for {customer}'):
            result = ask(self.room, lookup)
            self.assertEqual(result.state.get('issue_id'), self.issue.pk, result.answer)
            self.assertNotIn('confirmation', result.state)
            self.assertIn(self.number, result.answer)
        self.assertFalse(InvoiceSend.objects.exists())
        self.assertIn({'label': 'Tax', 'value': 'Not applied', 'detail': ''}, status.metrics)
        self.assertNotIn(self.number, ask(self.room, 'Check invoice PSL-INV-2001-1234', status).answer)
        with transaction.atomic():
            turn = chat_operations.reserve(self.staff, uuid4(), f'Download invoice PDF {self.number}', [])
        name, data = chat_operations.download(turn, invoice=True)
        self.assertEqual(name, f'{self.number}.pdf')
        self.assertIn(self.number, rules.text_of(data))
        with self.assertRaises(Http404):
            chat_operations.download(turn)
        with override_settings(INVOICE_EMAIL_FROM=''):
            self.assertEqual(ask(self.room, 'Email this invoice', status).status, 'Email unavailable')
        altered = ask(self.room, f'Email invoice {self.number} to stranger@example.invalid')
        self.assertNotIn('confirmation', altered.state)
        proposed = ask(self.room, 'Email this invoice', status)
        self.assertIn('procurement@client.example', proposed.answer)
        self.assertTrue(lines.needs_worker(self.room, 'Confirm invoice email', proposed.state))
        self.assertIn('confirmation', ask(self.room, 'yes', proposed).state)
        self.assertFalse(InvoiceSend.objects.exists())
        sent = self.confirm(proposed, 'Confirm invoice email')
        self.assertEqual(sent.status, 'Sent')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['procurement@client.example'])
        self.assertEqual(mail.outbox[0].attachments[0][0], name)
        replay = ask(self.room, 'Confirm invoice email', proposed)
        self.assertEqual(replay.state.get('asking'), 'confirm', replay.answer)
        self.assertIn('Copy', replay.answer)
        self.assertEqual(len(mail.outbox), 1)
        with self.assertRaises(Http404):
            chat_operations.download(turn, invoice=True)
        copy = ask(self.staff, f'Download invoice PDF {self.number}')
        filename, pdf = billing.download(self.staff, copy.state)
        self.assertEqual(filename, f'{self.number}-copy.pdf')
        self.assertIn('COPY', rules.text_of(pdf))
        manual = ask(self.room, 'Record manual invoice send; how: By hand; sent to: Client office; '
                     'sent on: today; address: skip', sent)
        self.assertEqual(self.confirm(manual, 'Confirm manual send').status, 'Copy recorded')
        ask(self.room, 'Confirm manual send', manual)
        self.assertEqual((InvoiceSend.objects.count(), InvoiceIssue.objects.count(), len(mail.outbox)), (2, 1, 1))
        self.assertNotIn('confirmation', ask(self.staff, f'Email invoice {self.number}').state)
        Grant.objects.filter(user=self.member, case=self.case, action='finance.read').update(active=False)
        self.assertFalse(lines.current(self.staff, copy.state))
        with self.assertRaises(PermissionDenied):
            billing.download(self.staff, copy.state)

    def test_staff_api_download_ownership_and_single_durable_email(self):
        lead, member = admit_department(self.lead, self.case, 'finance-lead', member=True)
        room = conversation(lead, self.case, 'chidi')
        card = assistant.reserve(lead, room.pk, uuid4(), f'Show me invoice {self.number}')
        self.assertEqual(card.status, 'answered')
        direct = f'/api/v1/assistant/turns/{card.pk}/invoice.pdf'
        self.assertIn(direct, [link['url'] for link in card.operation['result']['links'] if link['download']])
        pdf = assistant.reserve(lead, room.pk, uuid4(), f'Download invoice PDF {self.number}')
        self.assertEqual(pdf.status, 'answered', pdf.answer)
        url = f'/api/v1/assistant/turns/{pdf.pk}/invoice.pdf'
        self.client.force_login(member)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(direct).status_code, 404)
        self.client.force_login(lead)
        self.assertIn(self.number, rules.text_of(self.client.get(direct).content))
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(self.number, rules.text_of(response.content))
        self.assertEqual(self.client.get(url.replace('invoice.pdf', 'download')).status_code, 404)
        proposal = assistant.reserve(lead, room.pk, uuid4(), 'Email this invoice')
        self.assertIn('Confirm invoice email', proposal.answer)
        key = uuid4()
        def button(turn):
            response = self.client.get(f'/api/v1/assistant/turns/{turn.pk}')
            self.assertEqual(response.status_code, 200)
            return response.json()['result']['suggestions'][0]

        old_command = button(proposal)
        assistant.reserve(lead, room.pk, uuid4(), 'Cancel')
        replacement = assistant.reserve(lead, room.pk, uuid4(), f'Email invoice {self.number}')
        command = button(replacement)
        self.assertNotEqual(old_command, command)
        for stale in (old_command, 'Confirm invoice email', command.replace('invoice', 'manual')):
            with self.assertRaises(ValidationError):
                assistant.reserve(lead, room.pk, uuid4(), stale)
        rejected = self.client.post(f'/api/v1/assistant/conversations/{room.pk}/messages',
                                    {'text': old_command, 'idempotency_key': str(uuid4())},
                                    content_type='application/json')
        self.assertEqual(rejected.status_code, 409)
        send = assistant.reserve(lead, room.pk, key, command)
        self.assertEqual(send.status, 'queued', send.answer)
        self.assertFalse(InvoiceSend.objects.exists())
        claim = assistant.claim_turn(send.pk)
        from adapters import invoice_email
        deliver = invoice_email.send
        stop_key = uuid4()

        def stop_during_delivery(*args, **kwargs):
            self.assertEqual(InvoiceSend.objects.get().status, 'pending')
            active = assistant.reserve(lead, room.pk, stop_key, '/stop')
            self.assertEqual(active.status, 'running')
            self.assertTrue(active.operation['dispatching'])
            self.assertFalse(active.answer)
            return deliver(*args, **kwargs)

        with patch.object(invoice_email, 'send', side_effect=stop_during_delivery) as provider:
            self.assertTrue(assistant.answer_claim(claim, 'no-model-needed'))
        provider.assert_called_once()
        send.refresh_from_db()
        self.assertEqual(send.operation['result']['status'], 'Sent')
        self.assertEqual(assistant.reserve(lead, room.pk, stop_key, '/stop').operation, send.operation)
        self.assertFalse(assistant.answer_claim(claim, 'no-model-needed'))
        self.assertEqual(assistant.reserve(lead, room.pk, key, command).status, 'answered')
        self.assertEqual(InvoiceSend.objects.get().operation_key, key)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(direct).status_code, 404)
        # A team member can read the assigned project but cannot send a client email.
        employee = conversation(member, self.case, 'chidi')
        denied = ask(employee, f'Email invoice {self.number}')
        self.assertNotIn('confirmation', denied.state)
        self.assertNotIn('procurement@client.example', denied.answer)
        self.assertNotIn('confirmation', ask(employee, f'Request invoice correction {self.number}; reason: Typo').state)
        self.assertFalse(InvoiceCorrection.objects.exists())

    def test_reservation_pins_timeout_reconciliation_and_no_blind_retry(self):
        key = uuid4()
        values = dict(operation_key=key, expected_case=rev(self.case),
                      expected=invoice_sends.delivery_state(self.issue)['revision'])
        with patch('adapters.invoice_email.send', side_effect=TimeoutError) as provider:
            for stale in [dict(expected_case=values['expected_case'] - 1), dict(expected='0' * 64), dict(expected=None)]:
                with self.assertRaises(ValidationError):
                    invoice_sends.send_email(self.lead, self.case.pk, self.issue.pk, **(values | stale))
            for lookup, changed in [('contact', ('Another', 'different@example.invalid')), ('sent_before', True)]:
                with patch.object(invoice_sends, lookup, return_value=changed), self.assertRaises(ValidationError):
                    invoice_sends.send_email(self.lead, self.case.pk, self.issue.pk, **values)
            self.assertEqual(provider.call_count, 0)
            self.assertFalse(InvoiceSend.objects.exists())
            proposed = ask(self.room, f'Email invoice {self.number}')
            unknown = lines.handle(self.room, 'Confirm invoice email', proposed.state, str(key))
            self.assertEqual(unknown.status, 'Check the mailbox', unknown.answer)
            send = InvoiceSend.objects.get(operation_key=key)
            self.assertEqual(send.status, 'unknown')
            held = ask(self.room, 'Email this invoice', unknown)
            self.assertIn('Reconcile invoice email', held.suggestions)
            self.assertEqual(provider.call_count, 1)
            choice = ask(self.room, 'Reconcile invoice email', held)
            self.assertEqual(choice.state.get('asking'), 'outcome', choice.answer)
            note = ask(self.room, 'Not sent', choice)
            checked = ask(self.room, 'Mailbox log #124 confirms the message was rejected.', note)
            self.confirm(checked, 'Confirm email reconciliation')
            send.refresh_from_db()
            self.assertEqual(send.status, 'failed')
            with self.assertRaises(ValidationError):
                current = invoice_sends.delivery_state(self.issue)['revision']
                invoice_sends.send_email(self.lead, self.case.pk, self.issue.pk, **(values | {'expected': current}))
            self.assertEqual(provider.call_count, 1)
            refreshed = ask(self.room, 'Confirm invoice email', proposed)
            self.assertEqual(refreshed.state.get('asking'), 'confirm')
            self.assertEqual(provider.call_count, 1)
        retry = self.confirm(refreshed, 'Confirm invoice email')
        self.assertEqual(retry.status, 'Sent')
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(InvoiceSend.objects.get(status='sent').copy)

    def test_verified_payment_proof_partial_balance_duplicates_and_independence(self):
        command = f'Record invoice payment {self.number}; received on: today; how: Bank transfer; bank reference: GTB-1'
        too_much = ask(self.room, command + '; amount: 10000000')
        self.assertEqual(too_much.state.get('asking'), 'amount', too_much.answer)
        proof = ask(self.room, '200,000.25', too_much)
        self.assertEqual(proof.upload_case_id, str(self.case.pk), proof.answer)
        store = {}
        with patch('adapters.case_uploads.put', side_effect=store.__setitem__), \
                patch('adapters.case_uploads.read', side_effect=lambda item: store[item.key]):
            upload = upload_file(self.lead, self.case, SimpleUploadedFile('proof.pdf', b'%PDF-1.4\nsynthetic'))
            confirm = ask(self.room, 'My payment proof', proof, files=[upload.pk])
            self.assertTrue(confirm.state.get('durable'), confirm.answer)
            result = self.confirm(confirm, 'Confirm invoice payment')
            self.assertEqual(result.status, 'Part paid')
            self.assertEqual(cash.open_amount(self.issue), self.issue.invoice.amount - Decimal('200000.25'))
            self.assertIn('proof.pdf', CashAllocation.objects.get().evidence.body)
            ask(self.room, 'Confirm invoice payment', confirm)
        duplicate = ask(self.room, 'Skip', ask(self.room, command + '; amount: 200000.25'))
        self.assertEqual(ask(self.room, 'Confirm invoice payment', duplicate).status, 'On hold')
        for model in (CashReceipt, CashVerification, CashAssignment, CashAllocation):
            self.assertEqual(model.objects.count(), 1)
        correction = ask(self.room, f'Request invoice correction {self.number}; reason: Wrong date')
        self.assertIn('payments', correction.answer)
        self.assertFalse(InvoiceCorrection.objects.exists())
        second = command.replace('GTB-1', 'GTB-2') + '; amount: 1000'
        proposal = ask(self.room, 'Skip', ask(self.room, second))
        self.assertEqual(proposal.state.get('asking'), 'confirm', proposal.answer)
        policy(self.lead, self.case, 'D14.recorder_authority_ref', {'roles': ['Finance'], 'allow_reporter_verify': False})
        independent = ask(self.room, 'Confirm invoice payment', proposal)
        self.assertIn('separate', independent.answer)
        self.assertEqual(CashAllocation.objects.count(), 1)
        self.assertEqual(CashReceipt.objects.count(), 1)

    def test_short_payment_review_keeps_debt_and_rechecks_authority(self):
        from apps.finance.models import PaymentReleaseReservation, PaymentReminderDispatch
        from apps.policy.operator_drafts import draft_operator_policy
        from apps.policy.services import transition
        from apps.policy.short_payment_validators import COMPONENT

        for action in ('finance.short_payment.read', 'finance.short_payment.decide'):
            Grant.objects.get_or_create(case=self.case, user=self.lead, action=action)
        command = f'Record invoice payment {self.number}; received on: today; how: Bank transfer; bank reference: GTB-1'
        proposal = ask(self.room, 'Skip', ask(self.room, command + '; amount: 200000.25'))
        paid = self.confirm(proposal, 'Confirm invoice payment')
        debt = cash.open_amount(self.issue)
        self.assertIn('Check short payment', paid.suggestions)
        blocked = ask(self.room, 'The client underpaid', paid)
        self.assertIn('Short-payment rule needed', blocked.answer)
        self.assertIn('200,000.25', blocked.answer)
        self.assertNotIn('Review short payment', blocked.suggestions)
        config = draft_operator_policy(self.lead, self.case.pk, COMPONENT,
            {'reviewer_id': self.lead.pk, 'treatments': ['record_exception']},
            evidence(self.lead, self.case, 'policy_decision', 'Synthetic short payment decision').pk,
            timezone.now() - timedelta(seconds=1))
        transition(self.lead, config.pk, 'validated')
        transition(self.lead, config.pk, 'active')
        view = ask(self.room, f'Check short payment {self.number}')
        self.assertIn('Review short payment', view.suggestions)
        options = ask(self.room, 'Review short payment', view)
        self.assertEqual(options.state.get('asking'), 'treatment', options.answer)
        reason = ask(self.room, '1', options)
        confirm = ask(self.room, 'Remittance checked against the signed agreement.', reason)
        ask(self.room, 'yes', confirm)
        self.assertFalse(self.issue.short_payment_decisions.exists())
        saved = self.confirm(confirm, 'Confirm short payment decision')
        row = self.issue.short_payment_decisions.get()
        self.assertEqual(row.treatment, 'record_exception')
        self.assertEqual(row.actor_id, self.lead.pk)
        self.assertIn(f'Decision #{row.pk}', saved.answer)
        self.assertIn('Approve an exception', ask(self.room, 'Check short payment', saved).answer)
        self.assertEqual(cash.open_amount(self.issue), debt)
        self.assertFalse(PaymentReleaseReservation.objects.exists())
        self.assertFalse(PaymentReminderDispatch.objects.exists())
        Grant.objects.filter(case=self.case, user=self.lead, action='finance.short_payment.decide').update(active=False)
        self.assertFalse(lines.current(self.room, saved.state))

    def test_request_review_apply_replace_review_issue_and_verify_internal_delivery(self):
        original = ask(self.room, f'Download invoice PDF {self.number}')
        request = ask(self.staff, f'Request invoice correction {self.number}; reason: Check the due date')
        created = self.confirm(request, 'Confirm void request', room=self.staff)
        self.assertFalse(corrections.state(self.issue)['voided'])
        self.assertEqual(InvoiceCorrection.objects.count(), 1)
        self.assertNotIn('confirmation', ask(self.staff, 'Approve invoice correction', created).state)
        self.assertNotIn('confirmation', ask(self.room, f'Apply approved void {self.number}').state)
        approve = ask(self.room, f'Approve invoice correction {self.number}; note: Checked signed terms; '
                      'reason: Correct the due date')
        reviewed = self.confirm(approve, 'Confirm correction approval')
        self.assertEqual(FinancialCorrectionReview.objects.get().actor, self.lead)
        void = ask(self.room, 'Apply approved void', reviewed)
        self.confirm(void, 'Confirm approved void')
        self.assertTrue(corrections.state(self.issue)['voided'])
        for command in ('Check invoice', 'Download invoice PDF', 'Email invoice', 'Record manual invoice send'):
            held = ask(self.room, f'{command} {self.number}')
            self.assertEqual(held.status, 'Voided', held.answer)
            self.assertFalse(held.suggestions)
            self.assertFalse(any(link['download'] for link in held.links))
            self.assertNotIn('confirmation', held.state)
            self.assertTrue(lines.current(self.room, held.state))
        self.assertFalse(lines.current(self.room, original.state))
        with self.assertRaises(PermissionDenied):
            billing.download(self.room, original.state)
        draft = ask(self.staff, f'Prepare replacement invoice {self.number}; reference: INV-SIGNING-R1')
        self.confirm(draft, 'Confirm replacement draft', room=self.staff)
        self.assertEqual(InvoiceIssue.objects.count(), 1)
        self.assertNotIn('confirmation', ask(self.room, f'Issue replacement invoice {self.number}').state)
        review = ask(self.room, f'Approve replacement invoice {self.number}; note: Verified signed stage 1; '
                     'reason: Checked amount and deadline')
        approved = self.confirm(review, 'Confirm replacement approval')
        issue = ask(self.room, 'Issue replacement invoice', approved)
        delivered = self.confirm(issue, 'Confirm replacement issue')
        replacement = InvoiceNumber.objects.get(replaces=self.issue.number)
        self.assertEqual(delivered.state['issue_id'], replacement.issue_id)
        self.assertTrue(InvoiceDelivery.objects.filter(invoice=replacement.issue.invoice, job__status='confirmed').exists())
        self.assertIn(replacement.number, ask(self.room, 'Show billing stages').answer)
        self.assertIn(self.number, rules.text_of(billing.download(self.room, ask(self.room, 'Download invoice PDF', delivered).state)[1]))
        ask(self.room, 'Confirm replacement issue', issue)
        self.assertEqual((InvoiceNumber.objects.count(), InvoiceIssue.objects.count()), (2, 2))
        self.assertFalse(InvoiceSend.objects.exists())
        self.assertEqual(len(mail.outbox), 0)


@override_settings(**rules.EMAIL)
class UsageBillingChat(TransactionTestCase):
    """Reviewed service usage, its numbered invoice and a private, synthetic email backend."""
    source_setup = usage.ServiceInvoiceJourney.setUp
    accept = usage.ServiceInvoiceJourney.accept
    options = usage.ServiceInvoiceJourney.options
    start = usage.ServiceInvoiceJourney.start
    post = usage.ServiceInvoiceJourney.post
    approve_and_send = usage.ServiceInvoiceJourney.approve_and_send
    confirm = SignedBillingChat.confirm

    def setUp(self):
        self.source_setup()
        self.lead, self.member = admit_department(self.owner, self.case, 'finance-lead', member=True)
        batch = self.accept()
        usage.prices(self.owner, self.case, self.coverages)
        usage.configured(self.owner, self.case)
        usage.configuration(self.owner, self.case)
        self.client.force_login(self.lead)
        self.assertIn(batch.pk, [item['id'] for item in self.options()])
        result = self.start(batch)
        self.assertEqual(result.status_code, 200, result.content[:300])
        work = usage.FactoryWork.objects.get(pk=result.json()['work_id'])
        usage.factory.run_until_wait(work.pk)
        self.assertFalse(InvoiceIssue.objects.exists())
        self.approve_and_send(self.lead, self.member, self.owner, work)
        self.issue = InvoiceIssue.objects.get(invoice=work.invoice)
        self.number = self.issue.number.number
        self.room = conversation(self.lead, self.case, 'chidi')
        self.proof = evidence(self.owner, self.case, 'policy_decision', 'Synthetic billing contact record')

    def billing_contact(self, version):
        return ClientContactRevision.objects.create(
            case=self.case, purpose='billing', customer=self.issue.invoice.preparation.coverage.customer,
            client_name='Synthetic usage client', name='Billing office', number=version, actor=self.owner,
            email=f'billing-{version}@example.invalid', evidence=self.proof)

    def test_reviewed_usage_zero_tax_contact_pin_pdf_and_manual_copy(self):
        listing = ask(self.room, 'Show usage invoices')
        self.assertIn(self.number, listing.answer)
        status = ask(self.room, self.number, listing)
        self.assertEqual(status.state.get('issue_id'), self.issue.pk, status.answer)
        self.assertEqual({m['label']: m['value'] for m in status.metrics}, {
            'Net': 'NGN 20.00', 'Tax': 'NGN 0.00', 'Invoiced': 'NGN 20.00',
            'Paid': 'NGN 0.00', 'Balance': 'NGN 20.00',
        })
        self.assertNotIn('Record invoice payment', status.suggestions)
        for action in ('payment', 'correction', 'replacement', 'void', 'issue'):
            self.assertFalse(lines.current(self.room, {**status.state, 'action': action}))
        for command in ('Record invoice payment', 'Request invoice correction', 'Prepare replacement invoice'):
            self.assertNotIn('confirmation', ask(self.room, f'{command} {self.number}').state)
            self.assertNotIn('confirmation', ask(self.room, command, status).state)
        self.assertFalse(CashReceipt.objects.exists())
        self.assertFalse(InvoiceCorrection.objects.exists())
        pdf = ask(self.room, 'Download invoice PDF', status)
        self.assertTrue(lines.current(self.room, pdf.state))
        filename, data = billing.download(self.room, pdf.state)
        self.assertEqual(filename, f'{self.number}.pdf')
        printed = rules.text_of(data)
        self.assertIn('₦20', printed)
        self.assertIn('₦0', printed)
        self.assertNotIn('Tax: not applied', printed)
        self.assertEqual(ask(self.room, 'Email this invoice', status).status, 'Email unavailable')
        contact = self.billing_contact(1)
        proposal = ask(self.room, 'Email this invoice', status)
        self.assertIn(contact.email, proposal.answer)
        self.assertIn('Tax · NGN 0.00', proposal.answer)
        self.assertIn('Net · NGN 20.00', proposal.answer)
        member = conversation(self.member, self.case, 'chidi')
        denied = ask(member, f'Email invoice {self.number}')
        self.assertNotIn(contact.email, denied.answer)
        self.assertNotIn('confirmation', denied.state)
        # The contact alone changes without a change in the case revision.
        before = rev(self.case)
        updated = self.billing_contact(2)
        self.assertEqual(rev(self.case), before)
        refreshed = ask(self.room, 'Confirm invoice email', proposal)
        self.assertIn(updated.email, refreshed.answer)
        self.assertNotIn(contact.email, refreshed.answer)
        self.assertFalse(InvoiceSend.objects.exists())
        self.assertFalse(mail.outbox)
        sent = self.confirm(refreshed, 'Confirm invoice email')
        self.assertEqual(sent.status, 'Sent')
        self.assertEqual(mail.outbox[0].to, [updated.email])
        self.assertEqual(mail.outbox[0].attachments[0][0], filename)
        self.assertFalse(lines.current(self.room, pdf.state))
        with self.assertRaises(PermissionDenied):
            billing.download(self.room, pdf.state)
        copy = ask(self.room, 'Download invoice PDF', sent)
        self.assertIn('COPY', rules.text_of(billing.download(self.room, copy.state)[1]))
        manual = ask(self.room, 'Record manual invoice send; how: By hand; sent to: Billing office; '
                     'sent on: today; address: skip', copy)
        self.assertEqual(self.confirm(manual, 'Confirm manual send').status, 'Copy recorded')
        ask(self.room, 'Confirm manual send', manual)
        self.assertEqual((InvoiceSend.objects.count(), InvoiceIssue.objects.count(), len(mail.outbox)), (2, 1, 1))

    def test_active_and_abandoned_usage_reservation_need_different_responses(self):
        self.billing_contact(1)
        attempt, _ = invoice_sends._reserve(self.lead, self.case.pk, self.issue.pk, dict(
            kind='email', how='email', sent_on=timezone.localdate(), status='pending'))
        active = ask(self.room, f'Check usage invoice {self.number}')
        self.assertIn('Sending', active.answer)
        self.assertNotIn('Reconcile invoice email', active.suggestions)
        self.assertEqual(ask(self.room, 'Email this invoice', active).status, 'Sending')
        self.assertNotIn('asking', ask(self.room, 'Reconcile invoice email', active).state)
        InvoiceSend.objects.filter(pk=attempt.pk).update(created_at=timezone.now() - timedelta(days=1))
        stale = ask(self.room, f'Check invoice {self.number}')
        self.assertIn('Not known yet', stale.answer)
        self.assertIn('Reconcile invoice email', stale.suggestions)
        self.assertNotIn('Email this invoice', stale.suggestions)
        for action in ('Email this invoice', 'Record manual invoice send'):
            self.assertEqual(ask(self.room, action, stale).status, 'Check the mailbox')
        choice = ask(self.room, 'Reconcile invoice email', stale)
        self.assertEqual(choice.state.get('asking'), 'outcome', choice.answer)
        note = ask(self.room, 'Sent', choice)
        proposal = ask(self.room, 'Mailbox evidence #52 confirms receipt.', note)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'pending')
        self.confirm(proposal, 'Confirm email reconciliation')
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'sent')
        self.assertEqual(ask(self.room, 'Confirm email reconciliation', proposal).status, 'No unsettled result')
        self.assertEqual(InvoiceSend.objects.count(), 1)
        self.assertFalse(mail.outbox)
