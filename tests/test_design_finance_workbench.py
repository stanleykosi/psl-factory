from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.finance import cash, month_end, project_money, receivables
from apps.finance.models import ReceivableSnapshot
from apps.identity.models import Grant
from apps.policy.services import active_component, transition
from tests import settlement_helpers as finance
from tests.billing_helpers import policy, stage_policy
from tests.helpers import rev, setup_case, signed
from tests.obligation_helpers import issue_identified


class DesignFinanceWorkbenchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actor, cls.case, cls.coverage, cls.preparation, cls.evidence = finance.fixture()

    def test_project_money_displays_exact_signed_stages_and_unconfigured_terms(self):
        proof = signed(self.actor, self.case)['signature']
        stage_policy(self.actor, self.case, self.coverage, proof)
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/money'
        page = self.client.get(url, {'figure': 'signed_sow'})
        self.assertIn(f'Signed agreement · recorded signature {proof.pk}',
                      [source['label'] for source in page.json()['items'][0]['sources']])
        self.assertEqual(page.json()['items'][0]['due_date'], '2026-11-01')
        self.assertEqual(page.json()['items'][0]['amount'], '30.00')
        unknown = self.client.get(url, {'figure': 'uat'})
        self.assertIsNone(unknown.json()['items'][0]['due_date'])
        self.assertContains(unknown, 'The reviewed stage terms do not state an amount.')
        self.assertIn(f'Signed agreement · recorded signature {proof.pk}',
                      [source['label'] for source in unknown.json()['items'][0]['sources']])
        self.assertIsNone(unknown.json()['items'][0]['amount'])
        self.assertEqual(self.client.get(url, {'figure': 'unregistered-stage'}).status_code, 404)
        rule = active_component('D12.stage_terms', self.case)
        transition(self.actor, rule.pk, 'revoked')
        missing = self.client.get(url)
        self.assertContains(missing, 'Signed agreement')
        self.assertContains(missing, 'User acceptance testing')
        self.assertIsNone(missing.json()['items'][0]['amount'])
        missing_figure = self.client.get(url, {'figure': 'uat'})
        self.assertContains(missing_figure, 'There are no current reviewed terms for this stage.')
        self.assertIn(f'Signed agreement · recorded signature {proof.pk}',
                      [source['label'] for source in missing_figure.json()['items'][0]['sources']])
        self.assertNotContains(missing_figure, 'Reviewed contract stage terms')

    def test_project_money_separates_invoice_and_payment_and_resolves_exact_figure(self):
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/money'
        invoice = finance.draft(self.actor, self.case, self.preparation)
        figure = {'figure': f'invoice-{invoice.pk}'}
        page = self.client.get(url, figure)
        self.assertEqual(page.json()['items'][0]['currency'], 'NGN')
        self.assertContains(page, 'Recorded billing preparation')
        proposed = page.json()['items'][0]['invoices'][0]
        self.assertIsNone(proposed['paid'])
        self.assertIsNone(proposed['owed'])
        api = f'/api/v1/projects/{self.case.pk}/billing-invoices/{invoice.pk}'
        before = self.client.get(api).json()
        self.assertIsNone(before['paid'])
        self.assertIsNone(before['issue_id'])
        issue = issue_identified(self.actor, self.case, invoice, self.evidence)
        receipt, lot = finance.receipt(self.actor, self.case)
        finance.assign(self.actor, self.case, receipt, self.coverage, self.evidence)
        finance.allocate(self.actor, self.case, lot, issue, '25.00', self.evidence)
        page = self.client.get(url, figure)
        [line] = page.json()['items'][0]['invoices']
        self.assertEqual(Decimal(line['paid']), Decimal('25.00'))
        self.assertEqual(Decimal(line['owed']), invoice.amount - Decimal('25.00'))
        readback = self.client.get(api).json()
        self.assertEqual(Decimal(readback['paid']), Decimal('25.00'))
        self.assertEqual(Decimal(readback['owed']), invoice.amount - Decimal('25.00'))
        self.assertEqual(readback['issue_id'], issue.pk)
        self.assertContains(page, 'Applied receipt tx-cash-1')
        self.assertEqual(self.client.get(url, {'figure': 'invoice-900000000'}).status_code, 404)
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        denied = self.client.get(url, figure)
        self.assertNotContains(denied, invoice.reference, status_code=404)

    def test_project_money_reads_populated_current_stage_terms_without_assuming_invoices(self):
        proof = signed(self.actor, self.case)['signature']
        stage_policy(self.actor, self.case, self.coverage, proof)
        rule = active_component('D12.stage_terms', self.case)
        transition(self.actor, rule.pk, 'revoked')
        current = policy(self.actor, self.case, 'D12.stage_terms', [
            {'coverage_id': self.coverage.pk, 'stage': 'uat', 'amount': '42.50', 'due_date': '2026-12-02'},
            {'coverage_id': self.coverage.pk, 'stage': 'completion', 'amount': '63.75', 'due_date': '2026-12-16'},
        ])
        policy(self.actor, self.case, 'D12.uat_billing_predicate_ref', {
            'coverage_id': self.coverage.pk, 'stage': 'uat', 'milestone_name': 'Verified acceptance milestone',
        })
        self.client.force_login(self.actor)
        url = f'/api/v1/projects/{self.case.pk}/money'
        for stage, amount, due_date in [('uat', '42.50', '2026-12-02'), ('completion', '63.75', '2026-12-16')]:
            page = self.client.get(url, {'figure': stage})
            self.assertEqual(page.json()['items'][0]['due_date'], due_date)
            self.assertEqual(page.json()['items'][0]['currency'], 'NGN')
            self.assertIn(f'Reviewed contract stage terms · version {current.revision}',
                          [source['label'] for source in page.json()['items'][0]['sources']])
            self.assertEqual(page.json()['items'][0]['amount'], amount)
            self.assertEqual(page.json()['items'][0]['invoices'], [])
        rows = {row['key']: row for row in project_money.projection(self.actor, self.case)['rows']}
        self.assertEqual(rows['uat']['expected_name'], 'Verified acceptance milestone')
        self.assertIsNone(rows['completion']['completion'])
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_client_details_show_captured_coverage_and_only_verified_invoice_amounts(self):
        self.client.force_login(self.actor)
        invoice = finance.draft(self.actor, self.case, self.preparation)
        url = f'/api/v1/projects/{self.case.pk}/billing-invoices/{invoice.pk}'
        page = self.client.get(url).json()
        self.assertEqual(page['document']['customer'], self.coverage.customer)
        self.assertEqual(page['document']['service'], self.coverage.service)
        self.assertIsNone(page['paid'])
        self.assertIsNone(page['owed'])

        issue = issue_identified(self.actor, self.case, invoice, self.evidence)
        receipt, lot = finance.receipt(self.actor, self.case)
        finance.assign(self.actor, self.case, receipt, self.coverage, self.evidence)
        finance.allocate(self.actor, self.case, lot, issue, '25.00', self.evidence)
        group = self.client.get(url).json()
        self.assertEqual(Decimal(group['amount']), invoice.amount)
        self.assertEqual(Decimal(group['paid']), Decimal('25.00'))
        self.assertEqual(Decimal(group['owed']), invoice.amount - Decimal('25.00'))

        cash.reverse(self.actor, self.case.pk, 'lot', lot.pk, 'Finance', self.evidence['cash_correction'].pk,
                     'Synthetic reversal', rev(self.case))
        self.assertEqual(Decimal(self.client.get(url).json()['owed']), invoice.amount)
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        self.assertNotContains(self.client.get(url), self.coverage.customer, status_code=404)

    def test_company_month_uses_verified_receipt_dates_and_current_grants(self):
        self.client.force_login(self.actor)
        date = timezone.localtime().replace(day=15, hour=12, minute=0, second=0, microsecond=0) - timedelta(days=32)
        finance.receipt(self.actor, self.case, amount='72.00', received_at=date.isoformat())
        finance.receipt(self.actor, self.case, amount='99.00', received_at=date.isoformat(), verify=False, ref='unproven')
        url = '/api/v1/month-end'
        outsider, other = setup_case(username='outside-month-end')
        page = self.client.get(url, {'month': date.strftime('%Y-%m')})
        [report] = page.json()['workspaces']
        [cash_group] = report['cash']
        self.assertEqual((cash_group['currency'], cash_group['basis'], Decimal(cash_group['amount'])),
                         ('NGN', 'gross_including_tax', Decimal('72.00')))
        self.assertFalse(report['periods'])
        self.assertIsNone(report['receivables']['snapshot_id'])
        self.assertEqual(self.client.get(url, {'month': '0000-01'}).status_code, 422)
        self.client.force_login(outsider)
        scoped = self.client.get(url, {'month': date.strftime('%Y-%m')}).json()
        self.assertEqual([row['workspace']['case_id'] for row in scoped['workspaces']], [str(other.pk)])
        self.assertEqual(scoped['cash'], [])
        Grant.objects.filter(user=outsider, case=other, action='finance.read').update(active=False)
        self.assertEqual(self.client.get(url, {'month': date.strftime('%Y-%m')}).json()['workspaces'], [])

    def test_capture_shows_exact_reconciliation_and_holds_unauthorised_or_stale_writes(self):
        self.client.force_login(self.actor)
        month = timezone.localdate().strftime('%Y-%m')
        url = f'/api/v1/projects/{self.case.pk}/month-end'
        capture = url + '/receivables'
        invoice = finance.draft(self.actor, self.case, self.preparation)
        issue = issue_identified(self.actor, self.case, invoice, self.evidence)
        receipt, lot = finance.receipt(self.actor, self.case)
        finance.assign(self.actor, self.case, receipt, self.coverage, self.evidence)
        finance.allocate(self.actor, self.case, lot, issue, '25.00', self.evidence)
        finance.receipt(self.actor, self.case, verify=False, ref='reported-only')
        transition(self.actor, active_component('D14.allocation_rule_ref', self.case).pk, 'revoked')
        self.assertContains(self.client.get(url), 'No receivables capture in this month')
        self.assertEqual(self.client.get(capture).status_code, 405)
        data = {'month': month, 'revision': rev(self.case)}
        saved = self.client.post(capture, data, content_type='application/json')
        self.assertEqual(saved.status_code, 201, saved.content)
        row = ReceivableSnapshot.objects.get(case=self.case)
        page = self.client.get(url)
        self.assertContains(page, 'Captured on the selected date')
        self.assertEqual(page.json()['receivables']['snapshot_id'], row.pk)
        reconciliation = month_end.workspace_close(self.actor, self.case, month)['receivables']
        self.assertIn(('Reported cash awaiting verification', 1), reconciliation['exceptions'])
        [group] = reconciliation['groups']
        self.assertEqual(Decimal(group['receivable']), invoice.amount - Decimal('25.00'))
        self.assertEqual(Decimal(group['unallocated_cash']), Decimal('25.00'))
        self.assertIsNone(group['overdue'])
        self.assertEqual(self.client.post(capture, data, content_type='application/json').status_code, 409)
        self.assertEqual(ReceivableSnapshot.objects.filter(case=self.case).count(), 1)

        Grant.objects.filter(case=self.case, user=self.actor, action__in=['finance.receivables', 'payroll.read']).update(active=False)
        page = self.client.get(url)
        self.assertEqual(page.json()['receivables']['snapshot_id'], row.pk)
        self.assertFalse(page.json()['can_capture'])
        self.assertNotContains(page, 'Restricted payroll and staff costs')
        self.assertEqual(self.client.post(capture, dict(data, revision=rev(self.case)), content_type='application/json').status_code, 403)
        other, _ = setup_case(username='outside-captured-close')
        self.client.force_login(other)
        self.assertEqual(self.client.post(capture, data, content_type='application/json').status_code, 404)
        self.assertNotContains(self.client.get('/api/v1/month-end'), str(self.case.pk))

    def test_month_end_preserves_actual_earlier_and_exact_captures(self):
        self.client.force_login(self.actor)
        today = timezone.localdate()
        last = today.replace(day=1) - timedelta(days=1)
        month = last.strftime('%Y-%m')
        url = '/api/v1/month-end'
        invoice = finance.draft(self.actor, self.case, self.preparation)
        issue = issue_identified(self.actor, self.case, invoice, self.evidence)
        with patch('apps.finance.receivables.timezone.localdate', return_value=last - timedelta(days=2)):
            earlier = receivables.snapshot(self.actor, self.case.pk, timezone.localdate(), rev(self.case))
        page = self.client.get(url, {'month': month})
        self.assertContains(page, 'Earlier capture in this month')
        [entry] = page.json()['workspaces']
        self.assertEqual(entry['receivables']['snapshot_id'], earlier.pk)
        self.assertFalse(entry['can_capture'])
        saved = self.client.post(f'/api/v1/projects/{self.case.pk}/month-end/receivables',
                                 {'month': month, 'revision': rev(self.case)}, content_type='application/json')
        self.assertEqual(saved.status_code, 422)
        self.assertEqual(ReceivableSnapshot.objects.filter(case=self.case).count(), 1)
        with patch('apps.finance.receivables.timezone.localdate', return_value=last):
            exact = receivables.snapshot(self.actor, self.case.pk, last, rev(self.case))
        receipt, lot = finance.receipt(self.actor, self.case)
        finance.assign(self.actor, self.case, receipt, self.coverage, self.evidence)
        finance.allocate(self.actor, self.case, lot, issue, '25.00', self.evidence)
        page = self.client.get(url, {'month': month})
        self.assertContains(page, 'Captured on the selected date')
        [entry] = page.json()['workspaces']
        self.assertEqual(entry['receivables']['snapshot_id'], exact.pk)
        groups = month_end.workspace_close(self.actor, self.case, month)['receivables']['groups']
        self.assertEqual(Decimal(groups[0]['receivable']), invoice.amount)
        future = date(today.year + 1, 1, 1)
        self.assertContains(self.client.get(url, {'month': future.strftime('%Y-%m')}), 'Future month')
