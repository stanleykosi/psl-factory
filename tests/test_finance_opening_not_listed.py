"""Accounts QuickBooks does not list at the start of the year count as ₦0, labelled (design engineer, 24 Dec 2026).

QuickBooks leaves an account with nothing in it out of the opening trial balance. The opening counts as 0 only when the read is complete,
it is the company read and the openings QuickBooks does list add up to exactly zero. Real services and PostgreSQL, made-up books.
"""
import copy
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.finance import intuit_connection as oauth, ledger_layout, ledger_schedules, report_ledger
from apps.finance.report_books import Book
from apps.finance.report_models import ReportInput, ReportLedgerLayout, ReportLedgerReading

from .test_finance_report_gaps import CHART, GapCase, made_up_books
from .test_finance_report_ledger import account

LABEL = 'Not in QuickBooks at the start of the year'
# number: (QuickBooks type, opening, closing, the line of the reference workbook it sits on)
BALANCES = {'301': ('Bank', '500.00', '1620.00', 3), '310': ('Equity', '-500.00', '-500.00', 87),
            '150': ('Other Current Asset', None, '40.00', 37), '200': ('Other Current Liability', None, '-40.00', 60)}


def books(**changes):
    data = made_up_books()
    bank = data['accounts'][0]
    bank.update(opening=BALANCES['301'][1], closing=BALANCES['301'][2])
    data['accounts'] += [account(n, kind, closing, opening) for n, (kind, opening, closing, _) in BALANCES.items() if n != '301']
    data['counts']['trial'] = len(data['accounts'])
    for number, values in changes.items():
        next(a for a in data['accounts'] if a['number'] == number[1:]).update(values)
    return data


class Rule(SimpleTestCase):
    def found(self, data, number='150'):
        return ledger_schedules.openings(data)[number]

    def test_counted_only_when_the_listed_openings_add_up_to_exactly_zero(self):
        data = books()
        stored = copy.deepcopy(data)
        self.assertEqual(self.found(data), ('0.00', 'opening_not_listed', LABEL))
        self.assertEqual(self.found(data, '301'), ('500.00', '', ''))
        self.assertEqual(data, stored)                                   # the read is never written over
        # One kobo out, either way, and nothing is filled in.
        for off in ('500.01', '499.99'):
            value, basis, why = self.found(books(a301=dict(opening=off)))
            self.assertEqual((value, basis), (None, ''))
            self.assertIn('do not add up to zero', why)

    def test_income_and_cost_openings_are_part_of_the_sum(self):
        self.assertIsNone(self.found(books(a401=dict(opening='-10.00')))[0])
        self.assertEqual(self.found(books(a401=dict(opening='-10.00'), a301=dict(opening='510.00')))[0], '0.00')

    def test_held_for_an_incomplete_read_another_lane_or_no_openings_at_all(self):
        data = books()
        data['complete'] = False
        self.assertEqual(self.found(data)[0], None)
        self.assertIn('not complete', self.found(data)[2])
        data = books()
        data['lane'] = 'receivables'
        self.assertEqual(self.found(data), (None, '', ''))
        data = books(a301=dict(opening=None), a310=dict(opening=None))
        self.assertIn('returned no opening balances', self.found(data)[2])
        self.assertIsNone(self.found(data)[0])

    def test_a_missing_closing_balance_is_never_filled_in(self):
        data = books(a150=dict(opening='0.00', closing=None))
        self.assertEqual(self.found(data), ('0.00', '', ''))
        read = SimpleNamespace(payload=data, period=data['period'])
        link = SimpleNamespace(reading=read, selection=[dict(ref=ledger_schedules.identity(a)) for a in data['accounts']
                                                        if ledger_schedules.schedule(a, 'position')])
        self.assertFalse(ledger_schedules.complete_inventory(link, 'position'))

    def test_the_balance_sheet_inventory_is_complete_only_when_counted(self):
        for opening, expected in (('500.00', True), ('501.00', False)):
            data = books(a301=dict(opening=opening))
            read = SimpleNamespace(payload=data, period=data['period'])
            link = SimpleNamespace(reading=read, selection=[dict(ref=ledger_schedules.identity(a)) for a in data['accounts']
                                                            if ledger_schedules.schedule(a, 'position')])
            self.assertIs(ledger_schedules.complete_inventory(link, 'position'), expected)


class BalanceSheet(GapCase):
    def setUp(self):
        super().setUp()
        rows = {n: row for n, (_, _, row) in CHART.items()} | {n: row for n, (_, _, _, row) in BALANCES.items()}
        salt = 'd' * 40
        ReportLedgerLayout.objects.create(case=self.case, company=report_ledger.company_key(oauth.options()), sha256='e' * 64,
                                          rows={'salt': salt, 'rows': {ledger_layout.tag(salt, n): [row, ''] for n, row in rows.items()}})

    def test_made_with_the_label_on_screen_in_the_report_and_in_the_excel(self):
        data = books()
        read = self.read_books(data)
        stored = copy.deepcopy(read.payload)
        rows = {r['number']: r for r in self.client.get(self.url('accounts', self.period)).json()['books']['rows']}
        self.assertEqual((rows['150']['opening'], rows['150']['opening_basis'], rows['150']['opening_words']),
                         ('0.00', 'opening_not_listed', LABEL))
        self.assertEqual((rows['301']['opening'], rows['301']['opening_basis'], rows['301']['opening_words']), ('500.00', '', ''))

        row = self.draft('accounts')
        openings = {r['reference']: r for r in ReportInput.objects.get(source='position').records if r['basis'] == 'opening'}
        counted = [r for r in openings.values() if r['account'].endswith(LABEL)]
        self.assertEqual(sorted(r['amount'] for r in counted), ['0.00', '0.00'])    # a zero debt is never -0.00
        self.assertEqual(len(openings), 4)
        self.assertEqual(self.amount(row, 'balance9'), 40)
        figures = self.figures(row)
        for key in ('balance9', 'balance16', 'balance21', 'cash18', 'cash19'):
            self.assertIn(LABEL, figures[key]['note'], key)
        self.assertNotIn(LABEL, figures['cash44'].get('note', ''))                  # the listed openings carry no label
        self.assertNotIn(LABEL, figures['balance26'].get('note', ''))
        opening_checks = next(c for c in row['checks'] if c['label'] == 'Opening assets less liabilities and equity')
        self.assertTrue(opening_checks['passed'], opening_checks)

        book = self.workbook(row)
        notes = [value for (sheet, address), value in self.cells(book, 'Finance review') if address.startswith('F')]
        self.assertTrue(any(LABEL in str(v) for v in notes), notes)
        self.assertEqual(ReportLedgerReading.objects.get(pk=read.pk).payload, stored)

    @staticmethod
    def cells(book, sheet):
        return [((sheet, address), value) for address, (value, _) in book.read(sheet).items()]

    def test_openings_that_do_not_add_up_hold_the_balance_sheet_and_say_why(self):
        self.read_books(books(a301=dict(opening='500.01')))
        rows = {r['number']: r for r in self.client.get(self.url('accounts', self.period)).json()['books']['rows']}
        self.assertEqual((rows['150']['opening'], rows['150']['opening_basis']), (None, ''))
        self.assertIn('do not add up to zero', rows['150']['opening_words'])
        card = self.card('accounts')
        self.assertIn('do not add up to zero', str(card))
        self.draft('accounts')
        self.assertFalse(ReportInput.objects.filter(source='position').exists())

    def test_a_missing_closing_is_held_with_its_reason(self):
        self.read_books(books(a150=dict(opening='0.00', closing=None), a200=dict(closing='0.00'), a310=dict(closing='-500.00')))
        card = self.card('accounts')
        self.assertIn('a missing closing balance is never counted', str(card))
