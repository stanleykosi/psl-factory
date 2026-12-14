"""The Overview's revenue block: figures from real invoices and cash, per period, per authorised reader."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from apps.finance.models import InvoiceIssue
from apps.finance.overview_revenue import BadPeriod, window
from tests import settlement_helpers as s
from tests.obligation_helpers import issue_identified


class WindowTests(TestCase):
    def test_previous_period_is_the_same_length_immediately_before(self):
        from datetime import date

        first, last, p_first, p_last = window('30d', None, None, date(2027, 4, 19))
        self.assertEqual((first, last), (date(2027, 3, 21), date(2027, 4, 19)))
        self.assertEqual((p_first, p_last), (date(2027, 2, 19), date(2027, 3, 20)))
        self.assertEqual(window('today', None, None, date(2027, 4, 19))[2:], (date(2027, 4, 18), date(2027, 4, 18)))
        self.assertEqual(window('quarter', None, None, date(2027, 5, 2))[:2], (date(2027, 4, 1), date(2027, 5, 2)))
        self.assertEqual(window('year', None, None, date(2027, 5, 2))[:2], (date(2027, 1, 1), date(2027, 5, 2)))
        self.assertEqual(window('custom', date(2027, 4, 1), date(2027, 4, 10), date(2027, 5, 2))[2:], (date(2027, 3, 22), date(2027, 3, 31)))

    def test_bad_periods_are_refused(self):
        from datetime import date

        today = date(2027, 4, 19)
        for args in (('weekly', None, None), ('custom', None, None), ('custom', today, today - timedelta(days=1)),
                     ('custom', today, today + timedelta(days=1)), ('custom', date(2025, 1, 1), today)):
            with self.assertRaises(BadPeriod, msg=args):
                window(*args, today)


class OverviewRevenueTests(TestCase):
    def setUp(self):
        self.actor, self.case, self.cov, self.prep, self.proofs = s.fixture()
        self.client.force_login(self.actor)

    def read(self, **query):
        return self.client.get('/api/v1/overview', query)

    def issued(self):
        return issue_identified(self.actor, self.case, s.draft(self.actor, self.case, self.prep), self.proofs)

    def test_figures_come_from_issued_invoices_and_verified_cash(self):
        issue = self.issued()
        face = issue.invoice.amount
        receipt, lot = s.receipt(self.actor, self.case, '50.00')
        s.assign(self.actor, self.case, receipt, self.cov, self.proofs)
        s.allocate(self.actor, self.case, lot, issue, '10', self.proofs)
        unverified, _ = s.receipt(self.actor, self.case, '999.00', ref='tx-unverified', verify=False)
        body = self.read(period='7d').json()
        revenue = body['revenue']
        totals = revenue['totals']
        self.assertEqual(Decimal(totals['received']['value']), Decimal('50'))
        self.assertEqual(Decimal(totals['invoiced']['value']), face)
        self.assertEqual(Decimal(totals['still_owed']['value']), face - 10)
        self.assertEqual(totals['received']['previous'], '0.00')
        self.assertEqual(totals['invoices_sent'], 1)
        # The draft invoice's due date is yesterday, so what is still owed is overdue, from one client.
        self.assertEqual(Decimal(totals['overdue']['value']), face - 10)
        self.assertEqual(totals['overdue_clients'], 1)
        self.assertEqual(revenue['coverage'], {'connected': 1, 'total': 3, 'workspaces': 1, 'other_currency_left_out': 0})
        self.assertEqual(len(revenue['series']), 7)
        self.assertEqual(Decimal(revenue['series'][-1]['received']), Decimal('50'))
        self.assertEqual(Decimal(revenue['series'][-1]['invoiced']), face)
        self.assertEqual([x['connected'] for x in revenue['sources']], [True, False, False])
        self.assertIsNone(revenue['sources'][1]['figures'])
        self.assertEqual(Decimal(revenue['sources'][0]['weekly'][-1]['received']), Decimal('50'))

    def test_previous_period_holds_earlier_invoices(self):
        # Records are append-only, so the page is read ten days later instead of the invoice being back-dated.
        issue = self.issued()
        later = timezone.localdate() + timedelta(days=10)
        with patch('apps.finance.overview_revenue.timezone.localdate', return_value=later):
            revenue = self.read(period='7d').json()['revenue']
            longer = self.read(period='30d').json()['revenue']
        self.assertEqual(revenue['totals']['invoiced'], {'value': '0.00', 'previous': amount(issue.invoice.amount)})
        self.assertEqual(revenue['totals']['invoices_sent'], 0)
        # Still owed carries over: invoiced before this period and not yet paid.
        self.assertEqual(Decimal(revenue['totals']['still_owed']['value']), issue.invoice.amount)
        self.assertEqual(Decimal(revenue['totals']['still_owed']['previous']), issue.invoice.amount)
        self.assertEqual(Decimal(longer['totals']['invoiced']['value']), issue.invoice.amount)

    def test_a_person_without_finance_access_gets_no_revenue(self):
        self.issued()
        outsider = get_user_model().objects.create_user('overview-outsider', password='test-only-password')
        self.client.force_login(outsider)
        body = self.read().json()
        self.assertIsNone(body['revenue'])
        self.assertIn('lines', body)

    def test_a_workspace_the_reader_lost_is_left_out(self):
        from apps.identity.models import Grant

        self.issued()
        Grant.objects.filter(case=self.case, user=self.actor, action='finance.read').update(active=False)
        self.assertIsNone(self.read().json()['revenue'])

    def test_an_unknown_due_date_makes_overdue_unknown_not_zero(self):
        issue = self.issued()
        self.assertEqual(Decimal(self.read().json()['revenue']['totals']['overdue']['value']), issue.invoice.amount)
        with patch('apps.finance.signed_billing.due', return_value=None):
            totals = self.read().json()['revenue']['totals']
        self.assertIsNone(totals['overdue']['value'])
        self.assertIsNone(totals['overdue_clients'])
        self.assertEqual(Decimal(totals['still_owed']['value']), issue.invoice.amount)
        self.assertEqual(self.read().json()['revenue']['totals']['received']['value'], '0.00')

    def test_refused_periods(self):
        for query in ({'period': 'forever'}, {'period': 'custom'}, {'period': 'custom', 'from': 'x', 'to': '2020-01-01'},
                      {'period': 'custom', 'from': '2020-01-01', 'to': '2030-01-01'}):
            self.assertEqual(self.read(**query).status_code, 422, query)

    def test_custom_period_is_url_driven(self):
        today = timezone.localdate()
        body = self.read(period='custom', **{'from': (today - timedelta(days=2)).isoformat(), 'to': today.isoformat()}).json()
        self.assertEqual(body['revenue']['period']['days'], 3)
        self.assertEqual(len(body['revenue']['series']), 3)


def amount(value):
    from apps.finance.rules import amount_text

    return amount_text(value)
