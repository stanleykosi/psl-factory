"""A current draft can use only the accepted, still-matching accounting inputs."""
from decimal import Decimal

from django.test import TestCase, override_settings

from apps.agents import chat_report_book, chat_reports
from apps.finance import generation, report_ledger
from apps.finance.report_books import Book
from apps.finance.report_models import ReportLedgerReading
from . import test_chat_report_ledger as proposals
from .test_chat_report_ledger import account
from .test_intuit_connection import ORIGIN


@override_settings(CSRF_TRUSTED_ORIGINS=[ORIGIN])
class LedgerFreshnessTests(TestCase):
    examples = proposals.LedgerReviewTests.examples
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    setUp = proposals.LedgerReviewTests.setUp
    reading = proposals.LedgerReviewTests.reading
    supply = examples.supply
    bills = examples.bills
    finances = examples.finances
    operating = examples.operating

    def confirm(self, kind, source, period='2026-01', *, mappings=None):
        active = generation.active_inputs(self.case, period, kind)
        review = report_ledger.present(self.lead, self.case, period, kind, active)
        self.assertEqual(review['state'], 'ready')
        previous = active[source]
        selection = []
        for row in review['rows']:
            if row['source'] == source:
                code, unit = mappings[row['number']] if mappings else ('', '')
                selection.append(dict(ref=row['ref'], code=code, unit=unit))
        return report_ledger.accept(self.lead, self.case.pk, period, kind, dict(
            source=source, pin=review['pin'], prior=str(previous.pk if previous else 0),
            selection=selection, confirmed=True, note='Synthetic account check'))

    def calculate(self, kind, period='2026-01'):
        run = generation.Run(self.case, period, kind, self.member).calculate()
        return run, {f['key']: f['amount'] for f in run.result['figures']}

    def assert_withheld(self, run, batch):
        source = batch.source
        record = next(r for r in run.checklist() if r['source'] == source)
        self.assertEqual(record['status'], 'incomplete')
        self.assertEqual(record['count'], 0)
        self.assertEqual(record['prior'], str(batch.pk))
        self.assertEqual(record['version'], batch.version)
        self.assertIn('connected books changed', record['gaps'][0])
        self.assertEqual(run.rows[source], [])
        self.assertEqual(run.coverage[source], set())
        self.assertNotIn(source, run.result.get('ledger_sources', {}))
        self.assertNotIn(source, run.ledger)
        self.assertEqual(run.result['input_ids'][source], batch.pk)

    def test_matching_re_read_keeps_control_but_changed_reading_withholds_only_that_balance(self):
        self.bills()
        rows = [account('001', 'Accounts Receivable', '650.00')]
        original = self.reading(rows=rows)
        control = self.confirm('receivables', 'control')
        valid, before = self.calculate('receivables')
        self.assertEqual(before['ledger'], '650.00')
        duplicate = self.reading(rows=rows)
        self.assertNotEqual(duplicate.pk, original.pk)
        self.assertEqual(duplicate.fingerprint, original.fingerprint)
        same, figures = self.calculate('receivables')
        self.assertEqual(same.pin, valid.pin)
        self.assertEqual(figures['ledger'], '650.00')
        self.reading(rows=[account('001', 'Accounts Receivable', '700.00')])
        run, figures = self.calculate('receivables')
        self.assertNotEqual(run.pin, valid.pin)
        self.assert_withheld(run, control)
        self.assertEqual(figures['outstanding'], '650.00')
        self.assertIsNone(figures['ledger'])
        full = chat_reports._ready_metrics(run, {}, interim=False)
        self.assertNotIn('Ledger control', [m['label'] for m in full])
        self.assertTrue(any(m['detail'].startswith('Finance ·') for m in full))
        partial = chat_reports._ready_metrics(run, {}, interim=True)
        self.assertEqual([m['label'] for m in partial], ['Month-end inputs'])
        draft = Book(chat_report_book.preview(run, self.case, {'as_of': 'Synthetic test'}))
        self.assertIsNone(draft.value('SUMMARY', 'B169'))
        self.assertEqual(draft.value('SUMMARY', 'B168'), Decimal(650))
        workbook = Book(run.render())
        self.assertNotIn('Source control', workbook.paths)
        self.assertNotIn('Accounting evidence', workbook.paths)
        self.assertIn('Source bills', workbook.paths)
        self.assertIsNone(workbook.value('SUMMARY', 'B169'))

    def test_failed_bank_refresh_withholds_even_a_previously_valid_zero_until_reconfirmed(self):
        period = '2026-02'
        self.supply('plan', '\n'.join(f'2026-{m:02}-01,none,,,,,,,' for m in range(2, 7)), period)
        original = self.reading('forecast', [account('ABC', 'Bank', '0.00')], period=period)
        batch = self.confirm('forecast', 'banks', period)
        _, valid = self.calculate('forecast', period)
        self.assertEqual(valid['B34'], '0.00')
        self.assertEqual(valid['F35'], '0.00')
        payload = {'error': 'unavailable'}
        ReportLedgerReading.objects.create(
            actor=self.lead, case=self.case, lane=original.lane, period=period, grant=original.grant,
            payload=payload, fingerprint=report_ledger.fingerprint(self.case, period, original.lane, original.grant, payload))
        run, figures = self.calculate('forecast', period)
        self.assert_withheld(run, batch)
        for column in 'BCDEF':
            self.assertIsNone(figures[column + '34'])
            self.assertIsNone(figures[column + '35'])
            self.assertEqual(figures[column + '15'], '0.00')
        for raw in (chat_report_book.preview(run, self.case, {'as_of': 'Synthetic test'}), run.render()):
            workbook = Book(raw)
            self.assertIsNone(workbook.value('Sheet1', 'L24'))
            self.assertIsNone(workbook.value('Sheet1', 'B34'))
            self.assertIsNone(workbook.value('Sheet1', 'F35'))
            self.assertNotIn('Source banks', workbook.paths)
        self.reading('forecast', [account('ABC', 'Bank', '125.00')], period=period)
        still_missing, figures = self.calculate('forecast', period)
        self.assert_withheld(still_missing, batch)
        self.assertIsNone(figures['B34'])
        replaced = self.confirm('forecast', 'banks', period)
        self.assertEqual(replaced.version, batch.version + 1)
        restored, figures = self.calculate('forecast', period)
        self.assertEqual(figures['B34'], '125.00')
        self.assertEqual(figures['F35'], '125.00')
        self.assertEqual(restored.result['ledger_sources']['banks']['review'], replaced.ledger_source.pk)

    def test_company_and_unit_figures_drop_both_stale_schedules_then_recover_independently(self):
        self.finances()
        def company(balance, cost):
            return self.reading('accounts', [
                account('300', 'Bank', balance, opening='0.00'),
                account('400', 'Income', '-1000.00', monthly=['-1000.00']),
                account('500', 'Expense', cost, monthly=[cost]),
                account('501', 'Expense', '200.00', monthly=['200.00'])])
        costs = {'500': ('rent', 'SaaS'), '501': ('payroll', '')}
        balances = {'300': ('bank', '')}
        company('650.00', '150.00')
        expense = self.confirm('accounts', 'costs', mappings=costs)
        position = self.confirm('accounts', 'position', mappings=balances)
        valid, before = self.calculate('accounts')
        self.assertEqual(before['profit'], '650.00')
        self.assertEqual(before['balance8'], '650.00')
        self.assertEqual(valid.coverage['costs'], {'2026-01'})
        company('700.00', '100.00')
        run, figures = self.calculate('accounts')
        self.assert_withheld(run, expense)
        self.assert_withheld(run, position)
        self.assertEqual(figures['revenue'], '1000.00')
        self.assertEqual(figures['staff'], '-200.00')
        for key in ('profit', 'after_tax', 'expenses', 'balance8', 'balance16', 'cash44', 'cash48'):
            self.assertIsNone(figures[key], key)
        for raw in (chat_report_book.preview(run, self.case, {'as_of': 'Synthetic test'}), run.render()):
            workbook = Book(raw)
            self.assertIsNone(workbook.value('BalanceSheet', 'D29'))
            self.assertIsNone(workbook.value('Income statement', 'H27'))
            self.assertNotIn('Accounting evidence', workbook.paths)
            self.assertNotIn('Source costs', workbook.paths)
            self.assertNotIn('Source position', workbook.paths)
        units, figures = self.calculate('units')
        self.assert_withheld(units, expense)
        self.assertEqual(figures['X4'], '1000.00')
        self.assertIsNone(figures['X14'])
        self.assertIsNone(figures['units_ytd_14'])
        self.confirm('accounts', 'position', mappings=balances)
        partial, figures = self.calculate('accounts')
        self.assert_withheld(partial, expense)
        self.assertEqual(set(partial.ledger), {'position'})
        self.assertEqual(figures['balance8'], '700.00')
        self.assertIsNone(figures['profit'])
        book = Book(partial.render())
        self.assertIsNotNone(book.value('Accounting evidence', 'A2'))
        self.assertIsNone(book.value('Accounting evidence', 'A3'))
        self.assertIn('Source position', book.paths)
        self.assertNotIn('Source costs', book.paths)
        self.confirm('units', 'costs', mappings=costs)
        complete, figures = self.calculate('accounts')
        self.assertEqual(set(complete.ledger), {'position', 'costs'})
        self.assertEqual(figures['profit'], '700.00')
        self.assertEqual(self.calculate('units')[1]['X14'], '700.00')

    def test_a_new_reading_does_not_invalidate_unrelated_manual_evidence(self):
        self.bills()
        first, before = self.calculate('receivables')
        self.reading(rows=[account('001', 'Accounts Receivable', '720.00')])
        after, figures = self.calculate('receivables')
        self.assertEqual(after.pin, first.pin)
        self.assertEqual(figures['ledger'], before['ledger'])
        self.assertEqual(figures['ledger'], '650.00')
        self.assertFalse(after.withheld_ledger)
        self.assertIn('Source control', Book(after.render()).paths)
