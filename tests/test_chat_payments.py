"""PSL balance requests read invoice allocations, without initiating payment or calling QuickBooks."""
import os
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase

from apps.agents import assistant, chat_briefing, chat_operations, chat_payment_overview
from apps.agents.assistant_models import AssistantConversation
from apps.finance.models import CashAllocation
from apps.identity import teams
from apps.identity.team_models import StaffMembership
from . import test_finance_register as fixture


@patch.dict(os.environ, {'PSL_OPENROUTER_COORDINATION': '0', 'OPENROUTER_MODEL': ''})
class PaymentsInChat(TestCase):
    support = fixture.CompanyRegisterTests
    setUpTestData = classmethod(support.setUpTestData.__func__)
    pay = support.pay

    def room(self, user, scope='department'):
        return AssistantConversation.objects.create(actor=user, case=self.case, scope=scope, persona='chidi')

    def ask(self, chat, question):
        with patch('adapters.quickbooks_reports._get') as network:
            turn = assistant.reserve(chat.actor, chat.pk, uuid4(), question)
            self.assertEqual(turn.status, 'answered')
            self.assertIsNone(turn.started_work_id)
            self.assertEqual(turn.operation['tool'], 'briefing')
            network.assert_not_called()
        return turn

    def test_partial_payment_changes_the_verified_reading(self):
        chat = self.room(self.lead)
        invoice = self.issue.invoice
        before = CashAllocation.objects.count()
        opened = self.ask(chat, 'Any unpaid invoices?')
        number = self.issue.number.number
        self.assertNotEqual(number, invoice.reference)
        self.assertIn(number, opened.answer)
        self.assertNotIn(invoice.reference, opened.answer)
        self.assertIn(f'{invoice.currency} {invoice.amount:,.2f} outstanding', opened.answer)
        self.assertTrue(chat_operations.verified(opened))
        self.assertEqual(CashAllocation.objects.count(), before)
        self.pay()
        self.assertFalse(chat_operations.verified(opened))
        paid = self.ask(chat, 'Show me part-paid invoices')
        self.assertIn(f'{invoice.currency} {invoice.amount-10:,.2f} outstanding', paid.answer)
        self.assertIn(f'{invoice.currency} 10.00 paid', paid.answer)
        self.assertTrue(chat_operations.verified(paid))
        self.assertEqual(CashAllocation.objects.count(), before+1)
        role = StaffMembership.objects.get(case=self.case, user=self.lead, active=True)
        teams.revoke(self.admin, self.case.pk, role.pk, 'Synthetic fixture role removed')
        self.assertFalse(chat_operations.verified(paid))

    def test_home_only_chat_and_finance_member_cannot_read_another_projects_invoice(self):
        for chat in (self.room(self.lead, 'project'), self.room(self.member)):
            result = self.ask(chat, 'Which invoices are still outstanding?')
            self.assertNotIn(self.issue.invoice.reference, result.answer)
            self.assertNotIn(self.issue.number.number, result.answer)
            self.assertNotIn(self.coverage.customer, result.answer)
            self.assertNotIn('0.00', result.answer)

    def test_overdue_questions_use_the_registered_date_and_allocated_amount(self):
        chat = self.room(self.lead)
        invoice = self.issue.invoice
        late = self.ask(chat, "What's overdue?")
        self.assertIn(self.issue.number.number, late.answer)
        self.assertIn(f'Due {invoice.due_date:%d %b %Y}', late.answer)
        self.assertIn('1 day overdue', late.answer)
        self.assertIn(f'Verified overdue on this page · {invoice.currency} {invoice.amount:,.2f}', late.answer)
        self.assertIn('Prepare the follow-up list', late.operation['result']['suggestions'])
        self.pay()
        self.assertFalse(chat_operations.verified(late))
        late = self.ask(chat, 'Who owes us and for how long?')
        self.assertIn(f'Verified overdue on this page · {invoice.currency} {invoice.amount-10:,.2f}', late.answer)
        priority = self.ask(chat, 'Prepare the follow-up list')
        self.assertIn('longest overdue', priority.answer)
        self.assertIn('haven’t contacted anyone', priority.answer)
        self.assertIn(self.issue.number.number, priority.answer)
        self.assertTrue(chat_operations.verified(priority))

    def test_subtotals_separate_currencies_and_exclude_unconfirmed_age(self):
        def item(currency, basis, amount, age):
            return dict(currency=currency, basis=basis, owed=amount, age=age)
        shown = [item('NGN', 'gross_including_tax', '410', 2), item('USD', 'gross_including_tax', '2', 3),
                 item('NGN', 'gross_including_tax', '1.00000001', 1), item('NGN', 'net', '9', 1),
                 item('NGN', 'net', '10000', None), item('NGN', 'net', None, None)]
        late = chat_payment_overview._subtotal(shown, 'late')
        self.assertIn('NGN 411.00000001 (gross including tax)', late)
        self.assertIn('USD 2.00 (gross including tax)', late)
        self.assertIn('NGN 9.00 (net)', late)
        self.assertEqual(chat_payment_overview._subtotal(shown[-2:], 'late'), '')
        self.assertEqual(chat_payment_overview._subtotal(shown[-1:], 'all'), '')

    def test_registered_balances_remain_exact_without_exponents_or_rounding_to_zero(self):
        from decimal import Decimal
        from apps.agents.chat_types import money

        self.assertEqual(money('NGN', None), 'Awaiting reconciliation')
        self.assertEqual(money('NGN', Decimal('0E-8')), 'NGN 0.00')
        self.assertEqual(money('NGN', Decimal('0.00000001')), 'NGN 0.00000001')
        self.assertEqual(money('NGN', '-3100.10000000'), 'NGN -3,100.10')
        self.assertEqual(money('NGN', '2741994.01200'), 'NGN 2,741,994.012')

    def test_billing_and_quickbooks_commands_stay_separate(self):
        room = self.room(self.lead)
        for q in ('Which invoices are overdue?', 'Do we have unpaid invoices?', 'Any part-paid invoices?',
                  "What's overdue?", 'Which customers are overdue on PSL invoices?', 'Who should we chase first?',
                  'Who owes us and for how long?', 'Cash priorities for this week', 'Prepare the follow-up list'):
            self.assertEqual(chat_briefing._intent(q, {}, 'chidi'), 'balances')
            self.assertFalse(chat_briefing.matches(AssistantConversation(persona='tola'), q))
        for q in ('Show unpaid invoices in QuickBooks', 'Send reminders to overdue invoices',
                  'Approve this overdue invoice', 'Record payment on an unpaid invoice', 'Review my invoices'):
            self.assertFalse(chat_payment_overview.request(q.lower(), {}))
        self.assertEqual(chat_operations._route(room, 'List unpaid invoices in QuickBooks', '', {}, []), 'books')
        self.assertEqual(chat_operations._route(room, 'Which customers are overdue?', '', {}, []), 'books')
        self.assertEqual(chat_operations._route(room, 'Who owes us in QuickBooks?', '', {}, []), 'books')
        self.assertEqual(chat_operations._route(room, 'Review my invoices', '', {}, []), 'lines')
