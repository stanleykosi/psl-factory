"""Calendar cutoffs and compatibility with pre-check, append-only Finance extracts."""
import hashlib
from decimal import Decimal

from django.test import TestCase

from adapters import case_uploads
from apps.documents.contracts import digest
from apps.finance import generation, report_export, report_inputs, reports
from apps.finance.report_books import Book
from apps.finance.report_models import ReportAction, ReportEdition, ReportInput
from . import test_finance_generation as fixtures


class ReportBalanceDateTests(TestCase):
    examples = fixtures.GenerationTests
    setUpTestData = classmethod(examples.setUpTestData.__func__)
    setUp = examples.setUp
    post = examples.post
    url = examples.url
    supply = examples.supply
    generate = examples.generate
    cash_plan = examples.cash_plan
    review = examples.review

    def test_month_end_for_every_control_and_position_row(self):
        for month, end in [('2024-02', 29), ('2026-02', 28), ('2026-04', 30), ('2026-12', 31)]:
            with self.subTest(month=month):
                day = f'{month}-{end}'
                early = f'{month}-{end-1}'
                opening = f'{month[:4]}-01-01,A,opening,010,bank,0'
                self.supply('control', f'{day},A,010,0\n{early},B,020,1', month, expect=422)
                self.supply('position', f'{opening}\n{day},B,closing,010,bank,0'
                            + f'\n{early},C,closing,020,capital,0', month, expect=422)
                self.supply('position', f'{month}-01,A,opening,010,bank,0', month, expect=422)
                self.supply('control', f'{day},A,010,0\n{day},B,020,1', month)
                self.supply('position', f'{opening}\n{day},B,closing,010,bank,0', month)
        self.assertEqual(ReportInput.objects.count(), 8)

    def _legacy_input(self, source, lines):
        # Seed a pre-upgrade record directly. The current parser must reject these bytes.
        header = report_inputs.columns(source)
        raw = (','.join(header) + '\n' + lines + '\n').encode()
        records = [dict(zip(header, line.split(','))) for line in lines.splitlines()]
        sha = hashlib.sha256(raw).hexdigest()
        key = digest(['finance-input/v1', str(self.case.pk), source, '2026-01', sha])
        case_uploads.put(key, raw)
        return ReportInput.objects.create(case=self.case, actor=self.member, period='2026-01',
            source=source, version=1, key=key, sha256=sha, size=len(raw), records=records)

    def _legacy_edition(self, approved=False):
        self.supply('bills', '2026-01-03,B,Example,I1,2026-01-13,invoice,650,0')
        self.supply('settlements', '2026-01-31,none')
        legacy = self._legacy_input('control', '2026-01-31,L1,120,500\n2026-01-30,L2,121,150')
        # Recreate a historical edition under its original source identity and
        # closing total. No current review or generation endpoint may create it.
        run = generation.Run(self.case, '2026-01', 'receivables', self.member)
        links = {name: item.sha256 for name, item in run.batches.items()}
        pin = digest(['finance-build/v1', str(self.case.pk), '2026-01', 'receivables', links,
                      run.result['input_ids']])
        run.result['source_pin'] = pin
        run.result.pop('classification_rules', None)
        run.rows['control'] = legacy.records
        run.missing.clear()
        raw = run.calculate().render()
        sha = hashlib.sha256(raw).hexdigest()
        key = digest(['finance-generation/v1', str(self.case.pk), pin, sha])
        case_uploads.put(key, raw)
        row = ReportEdition.objects.create(case=self.case, actor=self.member, period='2026-01',
            kind='receivables', version=1, key=key, name='Historical.xlsx', sha256=sha, size=len(raw), result=run.result)
        view = reports.read(self.lead, row)
        payload = {k: view[k] for k in ('pin', 'figures', 'checks', 'activity')}
        ReportAction.objects.create(edition=row, actor=self.member, action='submitted',
                                    reason='Historical submission', payload=payload)
        if approved:
            receipt = report_export.publish(row, view)
            ReportAction.objects.create(edition=row, actor=self.lead, action='approved',
                                        reason='Historical sign-off', payload=dict(payload, publication=receipt))
        return legacy, row

    def test_existing_mixed_controls_block_approval_and_can_be_replaced(self):
        prior, row = self._legacy_edition()
        run = generation.Run(self.case, '2026-01', 'receivables', self.member).calculate()
        self.assertNotEqual(run.pin, row.result['source_pin'])
        control = next(item for item in run.checklist() if item['source'] == 'control')
        self.assertEqual(control['status'], 'incomplete')
        self.assertEqual(control['prior'], str(prior.pk))
        self.assertIn('2026-01-31', control['gaps'][0])
        figures = {f['key']: f['amount'] for f in run.result['figures']}
        self.assertIsNone(figures['ledger'])
        self.assertEqual(figures['outstanding'], '650.00')
        self.supply('control', '2026-01-31,L1,120,500\n2026-01-30,L2,121,150', prior=prior.pk, expect=422)
        self.client.force_login(self.lead)
        url = self.base + '/edition/' + str(row.pk)
        view = self.client.get(url).json()
        self.assertTrue(view['stale'])
        self.assertNotIn('approved', view['allowed'])
        refused = self.post(url, action='approved', pin=view['pin'], note='Attempt to approve the stale version')
        # An authorised reviewer with an outdated source gets a version conflict.
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(reports.status(row), 'submitted')
        self.assertFalse(ReportAction.objects.filter(edition=row, action='approved').exists())
        self.assertEqual(self.post(url, action='returned', pin=view['pin'], note='Use month-end balances').status_code, 200)
        self.client.force_login(self.member)
        self.supply('control', '2026-01-31,L1,120,500\n2026-01-31,L2,121,150', prior=prior.pk)
        fresh = self.generate('receivables', prior=row.pk)
        self.assertEqual(fresh['version'], 2)
        self.review(fresh)
        self.assertEqual(generation.prior_debt(self.case, '2026-02').pk, fresh['id'])

    def test_old_approval_is_readable_but_not_a_source_for_a_new_cash_plan(self):
        _, row = self._legacy_edition(approved=True)
        url = self.base + '/edition/' + str(row.pk)
        view = self.client.get(url).json()
        self.assertEqual(view['state'], 'approved')
        self.assertFalse(view['stale'])
        file = self.client.get(url + '/file')
        self.assertEqual(file.status_code, 200)
        self.assertEqual(Book(file.content).value('SUMMARY', 'B169'), Decimal('650'))
        self.cash_plan()
        plan = generation.Run(self.case, '2026-02', 'forecast', self.member).calculate()
        self.assertIsNone(plan.debt)
        self.assertTrue(plan.missing['plan'])
        self.assertFalse(ReportEdition.objects.filter(kind='forecast').exists())

    def test_previous_mixed_closing_does_not_hide_valid_opening_or_create_a_partial_total(self):
        prior = self._legacy_input('position', '2026-01-01,A,opening,010,bank,100\n'
                                   '2026-01-01,P,opening,011,placements,0\n'
                                   '2026-01-31,B,closing,010,bank,100\n2026-01-30,C,closing,020,capital,100')
        run = generation.Run(self.case, '2026-01', 'accounts', self.member).calculate()
        self.assertEqual(run.result['input_ids']['position'], prior.pk)
        figures = {f['key']: f['amount'] for f in run.result['figures']}
        self.assertIsNone(figures['balance8'])
        self.assertIsNone(figures['cash48'])
        self.assertEqual(figures['cash44'], '100.00')
        self.assertIn('2026-01-31', run.missing['position'][0])
