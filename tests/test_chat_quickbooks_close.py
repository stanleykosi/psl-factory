"""Real close and reconciliation paths. Only the QuickBooks HTTP response is synthetic."""
from datetime import date
import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from adapters import quickbooks_close, quickbooks_reports as qb


END = '2026-02-28'
MONTH = f" where TxnDate >= '2026-02-01' and TxnDate <= '{END}'"
YEAR = f" where TxnDate >= '2026-01-01' and TxnDate <= '{END}'"
COUNTS = dict(JournalEntry=1, Deposit=3, Transfer=0, Purchase=2, Class=4, Department=0, Budget=7)
OPTIONAL = {'select count(*) from ' + name + ('' if name in ('Class', 'Department', 'Budget') else MONTH): value
            for name, value in COUNTS.items()}
CHART = {'100': 'Bank', '300': 'Equity', '400': 'Income', '500': 'Expense'}


def journal(number, day, *movements):
    lines = []
    for i, (account, signed) in enumerate(movements, 1):
        detail = dict(AccountRef={'value': account}, PostingType='Debit' if signed > 0 else 'Credit')
        if account == '400':
            detail.update(Entity={'Type': 'Customer'}, ClassRef={'value': '1'})
        lines.append(dict(Id=str(i), DetailType='JournalEntryLineDetail', Amount=abs(signed),
                          JournalEntryLineDetail=detail, Description='private posting memo'))
    return dict(Id=str(number), DocNumber=f'J{number}', TxnDate=day, Line=lines)


SALE = journal(1, '2026-01-12', ('100', 120), ('400', -120))
REFUND = journal(2, '2026-02-07', ('100', -50), ('400', 20), ('500', 30))


def statement(name, start, end):
    header = dict(ReportName=name, StartPeriod=start, EndPeriod=end, Currency='NGN', ReportBasis='Accrual')
    columns = [dict(ColType='Account')]

    def cells(key, *numbers):
        return [dict(id=key), *(dict(value=str(value)) for value in numbers)]

    if name == 'TrialBalance':
        columns.extend(dict(ColType='Money', ColTitle=title) for title in ('Debit', 'Credit'))
        opening = end == '2025-12-31'
        balances = [('100', 50, ''), ('300', '', 50)] if opening else [
            ('100', 120, ''), ('300', '', 50), ('400', '', 100), ('500', 30, '')]
        total = 50 if opening else 150
        rows = [dict(ColData=cells(*row)) for row in balances]
        rows.append(dict(group='GrandTotal', Summary=dict(ColData=cells('', total, total))))
    elif name == 'ProfitAndLoss':
        for first, last in [('2026-01-01', '2026-01-31'), ('2026-02-01', end)]:
            columns.append(dict(ColType='Money', MetaData=[dict(Name='StartDate', Value=first),
                                                          dict(Name='EndDate', Value=last)]))
        columns.append(dict(ColType='Money'))
        rows = [dict(ColData=cells('400', 120, -20, 100)), dict(ColData=cells('500', '', 30, 30))]
    else:
        columns.append(dict(ColType='Money'))
        totals = {
            'BalanceSheet': dict(TotalAssets=120, TotalLiabilitiesAndEquity=120, BankAccounts=120, NetIncome=70),
            'CashFlow': dict(NetIncome=70, OperatingActivities=70, InvestingActivities=0, FinancingActivities=0,
                             CashIncrease=70, BeginningCash=50, EndingCash=120),
        }[name]
        rows = [dict(group=key, Summary=dict(ColData=cells('', value))) for key, value in totals.items()]
    return dict(Header=header, Columns={'Column': columns}, Rows={'Row': rows})


class CompanyCloseTests(SimpleTestCase):
    def capture(self, *, fallback=False, annual_unavailable=False):
        batches, single_counts, reports = [], [], []

        def response(request):
            url = urlsplit(request.full_url)
            endpoint = url.path.rsplit('/', 1)[-1]
            params = parse_qs(url.query)
            if endpoint == 'batch':
                self.assertEqual(request.get_method(), 'POST')
                items = json.loads(request.data)['BatchItemRequest']
                batches.append([item['Query'] for item in items])
                # Return counts out of order. A missing batch must fall back to the same seven GETs.
                return {'BatchItemResponse': [] if fallback else [
                    dict(bId=item['bId'], QueryResponse={'totalCount': OPTIONAL[item['Query']]})
                    for item in reversed(items)]}
            self.assertEqual(request.get_method(), 'GET')
            if endpoint != 'query':
                start, end = params['start_date'][0], params['end_date'][0]
                self.assertEqual(params['accounting_method'], ['Accrual'])
                if endpoint == 'ProfitAndLoss':
                    self.assertEqual(params['summarize_column_by'], ['Month'])
                reports.append((endpoint, start, end))
                return statement(endpoint, start, end)
            query = params['query'][0]
            if query in OPTIONAL:
                single_counts.append(query)
                return {'QueryResponse': {'totalCount': OPTIONAL[query]}}
            if ' from Account ' in query:
                self.assertIn('Active in (true, false)', query)
                if 'count(*)' in query:
                    return {'QueryResponse': {'totalCount': len(CHART)}}
                return {'QueryResponse': {'Account': [dict(Id=key, AcctNum='0' + key, Name=name, AccountType=name)
                                                       for key, name in CHART.items()]}}
            if query == 'select count(*) from JournalEntry' + YEAR:
                return {'QueryResponse': {'totalCount': 2}}
            self.assertTrue(query.startswith('select * from JournalEntry '))
            self.assertTrue(MONTH in query or YEAR in query)
            if YEAR in query and annual_unavailable:
                raise qb.Unavailable('timeout')
            return {'QueryResponse': {'JournalEntry': [REFUND, SALE] if YEAR in query else [REFUND]}}

        with patch.object(qb, '_json_response', side_effect=response):
            result = quickbooks_close.capture(('sandbox', '123'), 'synthetic', '2026-02', 'company', date(2026, 3, 1))
        self.assertEqual(len(batches), 1)
        self.assertCountEqual(batches[0], OPTIONAL)
        self.assertCountEqual(single_counts, OPTIONAL if fallback else [])
        self.assertCountEqual(reports, [('TrialBalance', '2025-01-01', '2025-12-31'),
                                        *((name, '2026-01-01', END) for name in
                                          ('TrialBalance', 'ProfitAndLoss', 'BalanceSheet', 'CashFlow'))])
        return result

    def test_batched_and_individual_counts_produce_identical_month_and_year_to_date_figures(self):
        result = self.capture()
        self.assertEqual(result, self.capture(fallback=True))
        self.assertEqual(result['issues'], {})
        self.assertEqual(result['counts'], dict(COUNTS, accounts=4, trial=4, profit=2, lines=3, customer=1, classified=1))
        self.assertEqual((result['start'], result['through'], result['complete']), ('2026-02-01', END, True))
        accounts = {item['id']: item for item in result['accounts']}
        self.assertEqual(accounts['400']['monthly'], ['-120.00', '20.00'])
        self.assertEqual(accounts['500']['monthly'], [None, '30.00'])
        self.assertEqual(accounts['400']['closing'], '-100.00')
        self.assertEqual(accounts['100']['journal'], dict(entries=1, debits='0.00', credits='50.00'))
        self.assertEqual([(row['journal'], row['line'], row['amount']) for row in result['sales']],
                         [('J1', '2', '120.00'), ('J2', '2', '-20.00')])
        self.assertNotIn('private posting memo', str(result))
        self.assertEqual(result['controls']['values']['result'], '70.00')
        # books with no fixed asset section: the total is unknown, and the read is still complete (asserted above)
        self.assertIsNone(result['controls']['values']['fixed_assets'])
        self.assertEqual(result['controls']['values']['closing'], '120.00')
        self.assertEqual(list(result['controls']['checks'].values()), [True] * 9)

    def test_unavailable_annual_journals_withhold_only_sales_and_preserve_monthly_evidence(self):
        expected = self.capture()
        del expected['sales']
        expected['issues']['sales'] = 'unavailable'
        self.assertEqual(self.capture(annual_unavailable=True), expected)


class JournalWindowTests(SimpleTestCase):
    def test_parallel_pages_are_reassembled_in_order_with_original_validation(self):
        from threading import Barrier
        pair = Barrier(2)

        def fetch(*args, offset, **kwargs):
            pair.wait(timeout=4)
            return [journal(i, END) for i in range(offset, min(offset + 250, 301))]

        with patch.object(qb, '_query', side_effect=fetch):
            rows = quickbooks_close.journal_entries(None, None, END, END, 300, annual=True)
        self.assertEqual(list(rows), list(map(str, range(1, 301))))

    def test_duplicate_across_pages_is_rejected(self):
        def fetch(*args, offset, **kwargs):
            return [journal(i, END) for i in range(1, 251)] if offset == 1 else [journal(1, END)]

        with patch.object(qb, '_query', side_effect=fetch), self.assertRaises(qb.Unavailable):
            quickbooks_close.journal_entries(None, None, END, END, 251, annual=True)
