"""C9.3 uses actual Finance receipts, current invoice balances and scoped chat history."""
from datetime import timedelta
import json
import os
from unittest.mock import patch
from uuid import uuid4

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.agents import assistant, chat_briefing, chat_client_payments as payments, chat_operations
from apps.agents.assistant_models import AssistantConversation
from apps.finance import cash, invoice_sends, payment_records
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from tests import settlement_helpers as settlement, test_finance_lead_invoice_permissions as roles
from tests import test_finance_register as fixture, test_psl_invoice_rules as rules
from tests.billing_helpers import coverage, evidence, policy
from tests.helpers import rev


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class ClientPayments(TestCase):
    setUpTestData = classmethod(fixture.CompanyRegisterTests.setUpTestData.__func__)

    def room(self, actor=None, scope='department'):
        return AssistantConversation.objects.create(actor=actor or self.lead, case=self.case, scope=scope, persona='chidi')

    def ask(self, chat, question):
        with patch('adapters.quickbooks_reports._get') as network:
            turn = assistant.reserve(chat.actor, chat.pk, uuid4(), question)
            self.assertEqual(turn.status, 'answered')
            self.assertIsNone(turn.started_work_id)
            self.assertEqual(turn.operation['tool'], 'briefing')
            network.assert_not_called()
        return turn

    def receive(self, ref='TRANSFER-001', amount='50.00', when=None, verify=True):
        return settlement.receipt(self.actor, self.project, amount, ref, verify,
                                  received_at=(when or (timezone.now() - timedelta(seconds=1))).isoformat())

    def test_independent_quickbooks_prompt_preserves_the_period_without_claiming_a_match(self):
        from apps.agents import chat_books
        chat = self.room()
        probe = self.ask(chat, 'What did a client pay this month?')
        self.assertIn('Which client', probe.answer)
        self.assertTrue(probe.operation['state']['choose'])
        query = 'List QuickBooks payments from 2025-11-01 to 2025-11-30'
        self.assertEqual(chat_operations._route(chat, query, 'briefing', {'mode': payments.MODE}, []), 'books')
        self.assertEqual(chat_books._kind(query.lower(), {}, {}), 'Payment')
        self.assertEqual(chat_books._bounds(query.lower(), {}), [('2025-11-01', '2025-11-30')])
        self.assertFalse(payments._book_lookup(self.room(self.member), '2025-11-01', '2025-11-30'))

    def test_client_phrases_leave_writes_invoices_and_quickbooks_alone(self):
        for text in ('What did Harbourline pay this month?', 'April payments from Harbourline.',
                     'Has Harbourline paid?', "Show Harbourline’s payments", 'Did ACME Services pay us last month?',
                     'How much did we receive from Ace?', 'Payments from Green & Blue in April 2025',
                     'Have we received anything from Ace?', 'Which payments did Acme make this month?'):
            self.assertEqual(chat_briefing._intent(text, {}, 'chidi'), payments.MODE, text)
            self.assertNotEqual(chat_briefing._intent(text, {}, 'tola'), payments.MODE, text)
        for text in ('Show unpaid invoices', 'Record a payment from Harbourline', 'Reverse a payment',
                     'Show QuickBooks payments', 'Show payments for invoice #2', 'Generate the payroll report',
                     'Start payment collection', 'Pay Harbourline', 'Show my invoice register', 'Verify a payment',
                     'Log a payment', 'Apply a payment', 'Mark Acme paid', 'Check a payment'):
            self.assertNotEqual(chat_briefing._intent(text, {}, 'chidi'), payments.MODE, text)

    def test_received_once_applied_separately_current_debt_and_reversals(self):
        chat = self.room()
        receipt, lot = self.receive()
        settlement.assign(self.actor, self.project, receipt, self.coverage, self.proof)
        first = settlement.allocate(self.actor, self.project, lot, self.issue, '10', self.proof)
        settlement.allocate(self.actor, self.project, lot, self.issue, '5', self.proof, key='part-2')
        self.receive('UNVERIFIED-REF', '95.00', verify=False)
        turn = self.ask(chat, 'What did client-example pay this month?')
        self.assertTrue(chat_operations.verified(turn))
        self.assertIn('NGN 50.00 received', turn.answer)
        self.assertIn('NGN 15.00 applied', turn.answer)
        self.assertIn('NGN 35.00 unapplied', turn.answer)
        self.assertIn(f'NGN {self.issue.invoice.amount - 15:,.2f}', turn.answer)
        self.assertEqual(turn.answer.count('TRANSFER-001'), 1)
        self.assertIn(self.issue.number.number, turn.answer)
        self.assertIn('Awaiting verification', turn.answer)
        self.assertNotIn('UNVERIFIED-REF', turn.answer)
        self.assertNotIn('NGN 95.00', turn.answer)
        self.assertIn('QuickBooks', turn.answer)

        def reverse(kind, pk):
            cash.reverse(self.actor, self.project.pk, kind, pk, 'Finance', self.proof['cash_correction'].pk,
                         'Synthetic correction to the recorded payment', rev(self.project))

        reverse('allocation', first.pk)
        self.assertFalse(chat_operations.verified(turn))
        changed = self.ask(chat, 'Has client-example paid?')
        self.assertIn('NGN 50.00 received', changed.answer)
        self.assertIn('NGN 5.00 applied', changed.answer)
        reverse('lot', lot.pk)
        self.assertFalse(chat_operations.verified(changed))
        removed = self.ask(chat, 'Has client-example paid?')
        self.assertNotIn('TRANSFER-001', removed.answer)
        self.assertIn('no verified Finance receipts', removed.answer)
        self.assertNotIn('NGN 0.00 received', removed.answer)

    def test_ambiguous_client_follow_up_preserves_period_and_checks_access(self):
        chat = self.room()
        coverage(self.actor, self.project, reference='another-account', customer='second-example',
                 contract='another-contract')
        prior = timezone.now().replace(day=1, hour=12) - timedelta(days=2)
        self.receive('EARLIER-TRANSFER', when=prior)
        self.receive('CURRENT-TRANSFER')
        choice = self.ask(chat, 'Last month payments from Example')
        self.assertIn('Which client', choice.answer)
        self.assertIn('second-example', choice.answer)
        self.assertNotIn('TRANSFER', choice.answer)
        answer = self.ask(chat, 'client-example')
        self.assertIn('EARLIER-TRANSFER', answer.answer)
        self.assertNotIn('CURRENT-TRANSFER', answer.answer)
        latest = self.ask(chat, 'What about this month?')
        self.assertIn('CURRENT-TRANSFER', latest.answer)
        self.assertNotIn('EARLIER-TRANSFER', latest.answer)
        for room in (self.room(scope='project'), self.room(self.member)):
            denied = self.ask(room, 'Has client-example paid?')
            self.assertNotIn('TRANSFER', denied.answer)
            self.assertNotIn(self.issue.number.number, denied.answer)
            self.assertNotIn(self.coverage.customer, denied.answer)
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'Synthetic role removed')
        self.assertFalse(chat_operations.verified(choice))
        self.assertFalse(chat_operations.verified(latest))

    def test_separate_currencies_and_unallocated_money_with_bounded_read_only_pages(self):
        chat = self.room()
        for index in range(5):
            self.receive(f'BANK-{index}', '20.00')
        source = json.loads(settlement.FIXTURE.read_text(encoding='utf-8'))['source']
        policy(self.actor, self.project, 'D14.receipt_verification_source_ref', dict(source, currency='USD'))
        value = dict(source=source['source'], transaction_ref='DOLLAR-1', customer=self.coverage.customer,
                     amount='32.00', currency='USD', amount_basis=source['amount_basis'],
                     received_at=(timezone.now() - timedelta(seconds=1)).isoformat())
        report = evidence(self.actor, self.project, 'cash_report', json.dumps(value))
        receipt = cash.report(self.actor, self.project.pk, report.pk, rev(self.project))
        proof = evidence(self.actor, self.project, 'cash_verification', json.dumps(value))
        cash.verify(self.actor, self.project.pk, receipt.pk, 'Finance', proof.pk, rev(self.project))
        with CaptureQueriesContext(connection) as captured:
            first = payments.reply(chat, chat_briefing._scope(chat), 'has client example paid', {})
        for query in captured:
            self.assertNotRegex(query['sql'], r'(?i)^\s*(?:INSERT|UPDATE|DELETE|MERGE)\b')
        self.assertLess(len(captured), 400)
        self.assertIn('USD 32.00 received', first.answer)
        self.assertIn('NGN 100.00 received', first.answer)
        self.assertNotIn('132.00', first.answer)
        self.assertIn('Unapplied', first.answer)
        self.assertIn('Next payments', first.suggestions)
        more = payments.reply(chat, chat_briefing._scope(chat), 'next payments', first.state)
        self.assertIn('BANK-0', more.answer)
        self.assertNotIn('DOLLAR-1', more.answer)
        self.assertNotIn('Next payments', more.suggestions)


@override_settings(**rules.EMAIL)
class SignedClientPayments(roles.FinanceLeadInvoiceLine, TransactionTestCase):
    def test_signed_stage_shows_recorded_method_bank_reference_and_next_stage(self):
        data, customer, lead = self.production()
        case = data['case']
        row = self.drafted(self.start(lead, data, customer, None, 'INV-PAYMENTS'))
        issue = self.approve(lead, row)
        chat = AssistantConversation.objects.create(actor=lead, case=assistant.open_anchor(lead, 'chidi'),
                                                    scope='department', persona='chidi')
        today = timezone.localdate()
        invoice_sends.record_sent(lead, case.pk, issue.pk, 'by_hand', 'Client finance office', today)
        payment_records.record(lead, case.pk, issue.pk, '2000000.00', today, 'Bank transfer', 'GTB-RECEIPT-1')
        question = f'What did {customer.customer} pay this month?'
        result = chat_briefing.handle(chat, question, {}, 'read-client-payments')
        self.assertEqual(result.state.get('mode'), payments.MODE, result.answer)
        for item in ('Bank transfer', 'GTB-RECEIPT-1', 'Finance Lead', 'UAT passed',
                     'NGN 2,000,000.00 received', 'NGN 4,237,000.00', issue.number.number,
                     today.strftime('%d %b %Y')):
            self.assertIn(item, result.answer)
        self.assertTrue(chat_briefing.current(chat, result.state))
