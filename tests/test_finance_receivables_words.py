"""What Chidi asks Finance to add for the receivables report, in the words a Finance person reads."""
import re

from django.test import SimpleTestCase

from apps.finance import report_inputs
from apps.finance.report_ledger import receivables_advice


class ReceivablesWords(SimpleTestCase):
    def said(self, **counts):
        return receivables_advice(counts, '2026-11-01', '2026-11-30')

    def test_it_says_what_quickbooks_has_and_what_to_add(self):
        words = self.said(Invoice=12, ageRows=1, Payment=1, CreditMemo=0)
        self.assertEqual(words['bills'],
                         'QuickBooks has 12 customer invoices for November 2026. Its list of what customers owe at 30 November 2026 has 1 '
                         'line, and I have only that number, not the details. Add every invoice still unpaid at 30 November 2026, old or '
                         'new, once each, with the customer, invoice number, amount and due date.')
        self.assertEqual(words['settlements'],
                         "QuickBooks has 1 customer payment and no credit notes for November 2026, but I can't see which invoice each one "
                         'belongs to. Add each payment, correction and amount of tax a customer held back, against its invoice.')

    def test_nothing_found_is_not_called_nothing_owed(self):
        words = self.said(Invoice=0, ageRows=0, Payment=0, CreditMemo=0)
        self.assertIn("QuickBooks has no customer invoices for November 2026. That doesn't mean nobody owes money.", words['bills'])
        self.assertIn('Its list of what customers owe at 30 November 2026 is empty.', words['bills'])

    def test_a_count_that_was_not_read_is_said_and_never_shown_as_none(self):
        words = self.said()
        self.assertIn("I couldn't read how many customer invoices QuickBooks has for November 2026.", words['bills'])
        self.assertIn("I couldn't read its list of unpaid customer entries.", words['bills'])
        self.assertIn("I couldn't read all the customer payments and credit notes QuickBooks has for November 2026.", words['settlements'])
        self.assertIn("I couldn't read all", self.said(Payment=4)['settlements'])

    def test_no_message_uses_developer_words_or_raw_dates(self):
        said = [*self.said(Invoice=3, ageRows=9, Payment=2, CreditMemo=1).values(), *self.said().values(),
                *(report_inputs.SPECS[key][2] for key in ('bills', 'settlements', 'control'))]
        for text in said:
            self.assertIsNone(re.search(r'\d{4}-\d\d|invoice records|detail rows|unconfirmed|enter type factory', text), text)
