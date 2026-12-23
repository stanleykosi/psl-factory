"""Regression cases from the Finance and workbook rescan. No accounting provider calls."""
from collections import defaultdict
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.finance import report_inputs, report_export, revenue, signed_billing
from apps.finance.generation import Run
from apps.finance.report_books import Book, MAIN
from apps.finance.report_calculations import calculate, CASH_SUMS, POSITION_SUMS, period_start
from apps.finance.report_collections import receivables
from apps.finance.report_layout import Layout
from apps.finance.reports import cross_checks
from tests.test_report_editions import workbook


class FinanceRescan(SimpleTestCase):
    def test_statement_totals_and_trusted_units(self):
        position = 'BalanceSheet'
        flows = 'Statement of Cashflows'
        cells = {(tab, 'C'+str(n)): 0 for tab, rules in [(position,POSITION_SUMS),(flows,CASH_SUMS)]
                 for n in set(rules).union(*rules.values())}
        for tab, values in [(position, {8:40,16:40,29:40,33:40,35:40}),
                            (flows, {n:40 for n in (6,8,16,21,25,43,45,48,51)})]:
            cells.update({(tab, 'C'+str(n)):v for n,v in values.items()})
        raw = workbook('accounts', cells)
        result = calculate(raw,'accounts','2026-04')
        for f in result['figures']:
            f['support'] = ''
        clean = Book(report_export.build(raw,dict(result,period='2026-04',version=1,state='draft',sha256='fixture')))
        for tab in ('Income statement','Notes 1-4',position,flows):
            self.assertIn('thousands', clean.label(tab,'A1'))
        self.assertEqual(clean.value('Income statement','H9'), 100)
        self.assertIn('NGN', clean.label('INCOME LINE','A1'))
        self.assertNotIn('Trial Balance', clean.paths)
        good = sum(not c['passed'] for c in result['checks'])
        for tab, n in [(position,8),(position,20),(position,31),(flows,23),(flows,28),
                       (flows,39),(flows,44),(flows,48)]:
            raw = workbook('accounts',cells | {(tab,'C'+str(n)):9999})
            run = calculate(raw,'accounts','2026-04')
            self.assertGreater(sum(not c['passed'] for c in run['checks']),good)

    def test_formula_gap_is_not_empty_or_zero(self):
        for formula in ('uncached', 'shared', 'empty', 'blank_value'):
            source = workbook('forecast',{('Sheet1','B4'):98765,('Sheet1','B15'):None,('Sheet1','B35'):None})
            data = BytesIO()
            with ZipFile(BytesIO(source)) as archive, ZipFile(data,'w') as target:
                for name in archive.namelist():
                    raw = archive.read(name)
                    if name == 'xl/worksheets/sheet1.xml':
                        root = ET.fromstring(raw)
                        cell = root.find(f".//{MAIN}c[@r='B4']")
                        cell.remove(cell.find(MAIN+'v'))
                        if formula == 'shared':
                            ET.SubElement(cell, MAIN+'f', t='shared', si='0')
                        elif formula != 'blank_value':
                            ET.SubElement(cell, MAIN+'f').text = '2+3'
                        if formula in ('empty','blank_value'):
                            ET.SubElement(cell, MAIN+'v')
                        raw = ET.tostring(root)
                    target.writestr(name,raw)
            result = calculate(data.getvalue(),'forecast','2026-09')
            figures = {f['key']:f for f in result['figures']}
            if formula == 'blank_value':
                self.assertNotIn('B4',figures)
                self.assertEqual(Decimal(result['generated']['Sheet1']['B15']),100)
                continue
            self.assertIn('formula', figures['B4']['gap'])
            self.assertIsNone(figures['B15']['amount'])
            self.assertIsNone(figures['B35']['amount'])
        for value in (None,0):
            raw = workbook('forecast',{('Sheet1','B4'):value,('Sheet1','B15'):None})
            run = calculate(raw,'forecast','2026-09')
            self.assertEqual(Decimal(run['generated']['Sheet1']['B15']),100)

    def test_exact_tracker_and_reconciliation(self):
        self.assertEqual(revenue.total([Decimal('10.005')]),'10.005')
        self.assertEqual(revenue.total(['0.00000001','1.005']),'1.00500001')
        self.assertIsNone(revenue.total(['10',None]))
        ledger = calculate(workbook('receivables',{('GL','D4'):Decimal('1.004')}),'receivables','2026-06')
        self.assertIn('-0.004',[c['difference'] for c in ledger['checks'] if not c['passed']])
        def row(key, value):
            return SimpleNamespace(result={'figures':[dict(key=key,amount=value)]})
        check = cross_checks({'units':row('X4','1.004'),'accounts':row('revenue','1')})[0]
        self.assertEqual((check['passed'],check['difference']),(False,'0.004'))

    def test_signed_rounding_cannot_consume_a_stage(self):
        for total in ('0.01','0.02','0.03'):
            with self.assertRaises(ValidationError):
                signed_billing.amounts(Decimal(total),[dict(percent=p) for p in (33,33,33,1)])
        self.assertEqual(signed_billing.amounts(Decimal('1'),[dict(percent=50)]*2),[Decimal('.50')]*2)

    def test_csv_width_and_count(self):
        for raw in (b','*50000, b','*7, b'x,y\n'*10002, b'"'+b'x\n'*20000+b'"'):
            with self.assertRaises(ValidationError):
                report_inputs.read_rows('settlements',SimpleNamespace(name='in.csv'),raw)

        with self.assertRaises(ValidationError):
            report_inputs.read_rows('settlements',SimpleNamespace(name='wide.csv'),
                                    (b','*15+b'x\n')*7501, headings=list(range(16)))
        self.assertEqual(report_inputs.read_rows('settlements', SimpleNamespace(name='ok.csv'),
                                                b'"one\ntwo",three\nfour,five'), [['one\ntwo','three'],['four','five']])

    def schedule(self, count, period):
        run = Run.__new__(Run)
        run.period = '2026-06'
        run.start = period_start(run.period)
        run.layout = Layout()
        run.ledger = {}
        run.result = {'checks':[], 'figures':[]}
        run.rows = dict(bills=[dict(customer=f'C{i}', invoice=f'I{i}', reference=f'R{i}', date='2026-06-01',
            due='2026-06-30', type='invoice', amount='100', tax='0') for i in range(count)],
            settlements=[],control=[dict(account='Bank',reference='GL',amount=str(count*100))])
        run.missing = defaultdict(list)
        run.batches = dict(bills=True, settlements=True)
        run.no_activity = run.coverage = {'settlements':{period}}
        receivables(run)
        return run

    def test_old_declaration_cannot_supply_coverage(self):
        raw = (','.join(report_inputs.columns('settlements'))+'\n2025-01-01,none').encode()
        with self.assertRaises(ValidationError):
            report_inputs.parse('settlements','2026-06',SimpleNamespace(name='s.csv'),raw)
        run = self.schedule(1,'2025-01')
        self.assertTrue(run.missing['settlements'])
        self.assertIsNone(run.layout.sheets['Open invoices'][2]['E'])
        self.assertIsNone(run.result['debts'][0]['amount'])
        self.assertFalse(any(c['passed'] for c in run.result['checks']))

    def test_ten_thousand_invoices_render_with_headers(self):
        run = self.schedule(10000,'2026-06')
        book = Book(run.layout.render())
        self.assertEqual(book.label('Open invoices 2','A1'),'Customer')
        self.assertEqual(sum(len(book.read(name)) for name in ('Open invoices','Open invoices 2')),90018)
        self.assertTrue(all(c['passed'] for c in run.result['checks']))
        self.assertEqual(book.value('SUMMARY 2',run.result['figures'][-2]['source'].split('!')[1]),1000000)
