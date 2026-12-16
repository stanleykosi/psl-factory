"""Keep journal coverage and dates verifiable across QuickBooks page and batch boundaries."""
from datetime import date
import json
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from adapters import quickbooks_close as close, quickbooks_reports as qb


COMPANY, TOKEN = ('sandbox', '123'), 'synthetic'
FIRST, LAST = '2026-01-01', '2026-11-30'
MONTH = date(2026, 11, 1), date(2026, 11, 30)


def query(request):
    return parse_qs(urlsplit(request.full_url).query)['query'][0]


def entries(first, size):
    return {'QueryResponse': {'JournalEntry': [
        {'Id': str(index), 'TxnDate': LAST} for index in range(first, first + size)
    ]}}


class JournalPages(SimpleTestCase):
    def read(self, count=511):
        return close.journal_entries(COMPANY, TOKEN, FIRST, LAST, count, annual=True)

    def test_bounded_annual_pages_and_smaller_fallback_continue_at_the_last_verified_offset(self):
        for shrink in (False, True):
            calls = []

            def provider(request):
                sql = query(request)
                self.assertIn(f"from JournalEntry where TxnDate >= '{FIRST}' and TxnDate <= '{LAST}'", sql)
                offset, limit = map(int, re.search(r' startposition (\d+) maxresults (\d+)$', sql).groups())
                calls.append((offset, limit))
                if shrink and offset == 251 and limit == 250:
                    raise qb.Unavailable('too_large')
                return entries(offset, min(512 - offset, limit))

            with patch.object(qb, '_json_response', provider):
                self.assertEqual(list(self.read()), [str(i) for i in range(1, 512)])
            expected = [(1, 250), (251, 250)]
            expected.extend([(251, 100), (351, 100), (451, 100)] if shrink else [(501, 250)])
            # Requests within each pair can arrive in either order. All offsets
            # and page sizes must be exact, and the output order is checked above.
            self.assertCountEqual(calls, expected)

    def test_short_duplicate_foreign_currency_and_out_of_period_journals_are_unusable(self):
        second = entries(251, 1)['QueryResponse']['JournalEntry'][0]
        for invalid, code in (([], 'partial'), ([dict(second, Id='1')], 'partial'),
                              ([dict(second, CurrencyRef={'value': 'USD'})], 'wrong_currency'),
                              ([dict(second, TxnDate='2026-12-01')], 'partial')):
            def provider(request):
                if ' startposition 1 ' in query(request):
                    return entries(1, 250)
                return {'QueryResponse': {'JournalEntry': invalid}}

            with self.subTest(code=code), patch.object(qb, '_json_response', provider):
                with self.assertRaisesRegex(qb.Unavailable, code):
                    self.read(251)

    def test_zero_capacity_and_invalid_journal_request_never_go_to_the_provider(self):
        with patch.object(qb, '_json_response') as network:
            self.assertEqual(self.read(0), {})
            for count in (-1, True, close.CAPACITY + 1):
                with self.assertRaisesRegex(qb.Unavailable, 'capacity'):
                    self.read(count)
            with self.assertRaises(ValueError):
                qb._query(COMPANY, TOKEN, 'Invoice', count=False, start=FIRST, end=LAST, journal_page=True)
            with self.assertRaises(ValueError):
                qb._query(COMPANY, TOKEN, 'JournalEntry', count=False, journal_page=True)
            network.assert_not_called()

    def test_no_automatic_retry_after_authority_throttle_or_an_unexpected_failure(self):
        for code in ('retry_after', 'rate_limit', 'not_permitted', 'reconnect', 'timeout'):
            with patch.object(qb, '_json_response', side_effect=qb.Unavailable(code)) as network:
                with self.assertRaisesRegex(qb.Unavailable, code):
                    self.read()
                offsets = [int(re.search(r' startposition (\d+)', query(call.args[0]))[1])
                           for call in network.call_args_list]
                self.assertCountEqual(offsets, [1, 251])  # No retry, fallback or third page.
            with patch.object(qb, '_json_response', side_effect=qb.Unavailable(code)) as network:
                with self.assertRaisesRegex(qb.Unavailable, code):
                    close.company_counts(COMPANY, TOKEN, {'JournalEntry': True}, *MONTH)
                self.assertEqual(network.call_count, 1)

    def test_oversize_first_page_cannot_mask_throttle_on_its_neighbour(self):
        from threading import Barrier
        pair = Barrier(2)

        def provider(request):
            pair.wait(timeout=4)
            raise qb.Unavailable('too_large' if ' startposition 1 ' in query(request) else 'rate_limit')

        with patch.object(qb, '_json_response', side_effect=provider) as network:
            with self.assertRaisesRegex(qb.Unavailable, 'rate_limit'):
                self.read()
            self.assertEqual(network.call_count, 2)

    def test_batch_dates_are_canonical_and_cannot_modify_the_query(self):
        with patch.object(qb, '_json_response') as network:
            for dates in ((FIRST,), (LAST, FIRST), (FIRST, LAST + "' or Id='1"), ('2026-02-29', LAST), (None, LAST)):
                with self.assertRaises(ValueError):
                    qb.batch_counts(COMPANY, TOKEN, ['JournalEntry'], transaction_dates=dates)
            network.assert_not_called()

    def test_only_missing_counts_are_recovered_and_unavailable_counts_are_never_zero(self):
        requests = []

        def provider(request):
            requests.append(request)
            if request.data:
                items = json.loads(request.data)['BatchItemRequest']
                self.assertEqual(items[1]['Query'], 'select count(*) from Class')
                return {'BatchItemResponse': [
                    {'bId': items[1]['bId'], 'QueryResponse': {'totalCount': 0}},
                    {'bId': items[2]['bId'], 'Fault': {}},
                ]}
            if 'from Department' in query(request):
                raise qb.Unavailable('unexpected_reply')
            self.assertEqual(query(request), "select count(*) from JournalEntry where TxnDate >= '2026-11-01' "
                             "and TxnDate <= '2026-11-30'")
            return {'QueryResponse': {'totalCount': 53}}

        with patch.object(qb, '_json_response', provider):
            counts, issues = close.company_counts(
                COMPANY, TOKEN, {'JournalEntry': True, 'Class': False, 'Department': False}, *MONTH)
        self.assertEqual(len(requests), 3)
        self.assertEqual(counts, {'JournalEntry': 53, 'Class': 0})
        self.assertEqual(issues, {'Department': 'unexpected_reply'})
