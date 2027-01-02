"""The private template comparison uses synthetic native snapshots and no provider requests."""
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from apps.agents.chat_template_workbook import render
from apps.core.models import Case
from apps.finance import generation, ledger_layout, ledger_sales, report_inputs, report_ledger
from apps.finance.report_books import Book, MAIN, xml
from apps.finance.report_models import ReportLedgerLayout, ReportLedgerReading
from . import test_finance_generation as fixtures, test_finance_report_ledger as ledger, test_ledger_sales as posted

OBSERVED = '2026-12-14 10:45 WAT'


def snapshot(payload, case=None):
    case = case or Case(kind='project', synthetic=True)
    grant = 'a' * 64
    signature = report_ledger.fingerprint(case, payload['period'], 'company', grant, payload)
    return ReportLedgerReading(case=case, period=payload['period'], lane='company', grant=grant,
                               payload=payload, fingerprint=signature)


def reference(case):
    salt = '4' * 40
    numbers = {3: '003', 90: '401', 91: '501', 85: '705'}
    rows = {}
    for i in range(3, 169):
        code = numbers.get(i, str(1000 + i))
        cached = ledger_layout.tag(salt, code, -100000) if i in (3, 90) else ''
        rows[ledger_layout.tag(salt, code)] = [i, cached]
    return ReportLedgerLayout(case=case, rows={'salt': salt, 'rows': rows}, sha256='b' * 64)


def payload():
    data = ledger.sample('company')
    data['accounts'][0].update(number='003', name='=1+2')
    data['sales'] = posted.rows().reconcile({'401': {'type': 'Income'}}, {'401': ['-1000.00']}, date(2026, 1, 31))
    return data


class PrivateTemplateTests(SimpleTestCase):
    def test_passive_exact_postings_without_descriptions_or_importable_classification(self):
        data = payload()
        data['sales'][0].update(description='private memo', customer='private customer', unit='private unit')
        read = snapshot(data)
        raw = render(read, reference(read.case), 'accounts', [], OBSERVED)
        book = Book(raw)
        self.assertEqual(list(book.paths), ['Template check', 'Account matches', 'Posted sales', 'Monthly checks'])
        self.assertIn(OBSERVED, book.label('Template check', 'A3'))
        self.assertIn('Unapproved', book.label('Template check', 'A1'))
        self.assertEqual(book.value('Account matches', 'A5'), '003')
        self.assertEqual(book.read('Account matches')['B5'], ('=1+2', ''))
        self.assertEqual(book.value('Account matches', 'D5'), Decimal('0.00'))
        self.assertIsNone(book.value('Account matches', 'D6'))
        self.assertEqual(book.value('Account matches', 'E6'), Decimal('-1000.00'))
        self.assertEqual(book.value('Account matches', 'F6'), Decimal('-1000.00'))
        self.assertEqual(book.label('Account matches', 'G6'), '90')
        self.assertEqual(book.label('Account matches', 'I6'), 'Number matched')
        self.assertEqual([book.value('Posted sales', c + '5') for c in 'ABCDEFGH'],
                         ['A1', '1', '2026-01-02', '401', 'Private account 401', '90', 'baas', Decimal('1100.00')])
        self.assertEqual(book.value('Posted sales', 'H6'), Decimal('-100.00'))
        self.assertEqual(book.value('Monthly checks', 'B4'), Decimal('1000.00'))
        self.assertEqual(book.value('Monthly checks', 'C4'), Decimal('650.00'))
        for tab, path in book.paths.items():
            self.assertFalse(any(formula for _, formula in book.read(tab).values()))
            if tab in ('Posted sales', 'Account matches'):
                root = xml(book.archive.read(path))
                self.assertTrue(root.find(MAIN + 'autoFilter').get('ref').startswith('A4:'))
                self.assertFalse(list(root.iter(MAIN + 'dataValidation')))
        for key in ('private memo', 'private customer', 'private unit', data['sales'][0]['ref'], read.grant):
            self.assertNotIn(key, str(book.cache))
        with self.assertRaises(ValidationError):
            report_inputs.read_rows('sales', SimpleUploadedFile('analysis.xlsx', raw), raw,
                                    headings=ledger_sales.COLUMNS)

    def test_no_name_matching_or_partial_postings_with_missing_or_ambiguous_reference(self):
        for code, unique, expected in (('', False, 'Missing number'), ('401', False, 'Duplicate number'),
                                       ('999', True, 'No matching row'), ('401', True, 'No reference')):
            with self.subTest(expected=expected):
                data = payload()
                data['accounts'][1].update(number=code, unique=unique, name='BaaS')
                read = snapshot(data)
                layout = None if expected == 'No reference' else reference(read.case)
                book = Book(render(read, layout, 'units', [], OBSERVED))
                self.assertNotIn('Posted sales', book.paths)
                self.assertIsNone(book.value('Account matches', 'G6'))
                self.assertIsNone(book.value('Account matches', 'H6'))
                self.assertEqual(book.label('Account matches', 'I6'), expected)
                self.assertIn('Business-unit financials', book.label('Template check', 'A1'))

    def test_verified_empty_postings_differ_from_unavailable_sales(self):
        data = ledger.sample('company')
        data['accounts'][1].update(closing='0.00', monthly=['0.00'])
        for available in (False, True):
            if available:
                data['sales'] = []
            read = snapshot(data)
            book = Book(render(read, reference(read.case), 'accounts', [], OBSERVED))
            self.assertEqual(book.label('Template check', 'C5'), '0' if available else 'Unavailable')
            self.assertNotIn('Posted sales', book.paths)
            self.assertEqual(book.value('Monthly checks', 'B4'), Decimal('0.00'))

    def test_open_month_income_unknown_zero_profit_signs_and_incomplete_controls(self):
        data = ledger.sample('company')
        data.update(period='2026-11', start='2026-11-01', through='2026-11-19', complete=False,
                    issues={'sales': 'unavailable'},
                    controls={'values': {'assets': '1234567890123456.78', 'opening': '0.00', 'operating': '-3.50'},
                              'checks': {'balanced': None, 'assets': False, 'opening': True}})
        for account in data['accounts']:
            if account['monthly']:
                account['monthly'].extend(['0.00'] + [None] * 9)
        read = snapshot(data)
        book = Book(render(read, reference(read.case), 'accounts', [], OBSERVED))
        self.assertIn('Open month', book.label('Template check', 'A2'))
        self.assertNotIn('Posted sales', book.paths)
        self.assertEqual(book.value('Monthly checks', 'B5'), Decimal('0.00'))
        self.assertEqual(book.value('Monthly checks', 'C5'), Decimal('0.00'))
        self.assertIsNone(book.value('Account matches', 'F6'))
        self.assertEqual(book.label('Monthly checks', 'A14'), '2026-11')
        self.assertIsNone(book.value('Monthly checks', 'B14'))
        self.assertIsNone(book.value('Monthly checks', 'C14'))
        self.assertIn('Open month', book.label('Monthly checks', 'D14'))
        self.assertEqual(book.value('Monthly checks', 'B16'), '1234567890123456.78')
        self.assertEqual(book.label('Monthly checks', 'C16'), 'Differs')
        self.assertEqual(book.label('Monthly checks', 'C17'), 'Unavailable')
        self.assertEqual(book.value('Monthly checks', 'B21'), Decimal('0.00'))
        self.assertEqual(book.label('Monthly checks', 'C21'), 'Agrees')
        self.assertEqual(book.value('Monthly checks', 'B22'), Decimal('-3.50'))

    def test_reference_amounts_compare_only_for_closed_april_and_debt_conflict_is_flagged(self):
        data = payload()
        data.update(period='2026-04', start='2026-04-01', through='2026-04-30')
        for account in data['accounts']:
            if account['monthly']:
                account['monthly'].extend([None] * 3)
        data['accounts'].append(ledger.account('705', 'Long Term Liability', '-10.00'))
        for complete in (True, False):
            data['complete'] = complete
            read = snapshot(data)
            book = Book(render(read, reference(read.case), 'accounts', [], OBSERVED))
            self.assertEqual(book.label('Account matches', 'I5'),
                             'April balance differs' if complete else 'Number matched')
            # a finished April with nothing posted since January says so beside its ₦0 month
            self.assertEqual(book.label('Account matches', 'I6'),
                             'April balance matches · No postings in QuickBooks this month' if complete else 'Number matched')
            self.assertEqual(book.label('Account matches', 'I10'), 'Check debt vs equity')

    def test_invalid_scope_changed_source_and_inconsistent_dates_fail_closed(self):
        read = snapshot(payload())
        with self.assertRaises(ValidationError):
            render(read, reference(Case()), 'accounts', [], OBSERVED)
        with self.assertRaises(ValidationError):
            render(read, None, 'forecast', [], OBSERVED)
        read.payload['sales'][0]['amount'] = '999.00'
        with self.assertRaises(ValidationError):
            render(read, reference(read.case), 'accounts', [], OBSERVED)
        for changes in ({'through': '2026-01-26'}, {'through': '2025-01-31'},
                        {'start': '2026-02-01'}, {'lane': 'forecast'}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                render(snapshot(dict(payload(), **changes)), None, 'accounts', [], OBSERVED)


class FinanceChecklistTests(TestCase):
    examples = fixtures.GenerationTests
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    setUp = examples.setUp
    supply = examples.supply
    finances = examples.finances
    operating = examples.operating

    def test_real_checklist_remains_distinct_from_unapproved_company_evidence(self):
        read = snapshot(payload(), self.case)
        for supplied in (False, True):
            if supplied:
                self.finances()
                # Count the complete Finance file, including explicit zero rows.
                sales = report_inputs.current(self.case, '2026-01')['sales']
            checks = generation.Run(self.case, '2026-01', 'accounts', self.lead).calculate().checklist()
            with self.assertNumQueries(0):
                raw = render(read, reference(self.case), 'accounts', checks, OBSERVED)
            book = Book(raw)
            self.assertEqual(book.label('Template check', 'A5'), '6 of 6 received' if supplied else '0 of 6 received')
            self.assertEqual(book.label('Template check', 'B8'), 'Received' if supplied else 'Missing')
            self.assertEqual(book.value('Template check', 'C8'), 'v1' if supplied else None)
            self.assertEqual(book.value('Template check', 'D8'), str(len(sales.records)) if supplied else None)
            if not supplied:
                self.assertIn('Supply records or confirm no activity', str(book.read('Template check')))
            self.assertIsNone(read.pk)
