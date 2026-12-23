"""Allowlisted, bounded QuickBooks Accounting reads for the Finance Lead's company view.

No model-provided SQL, credentials, download URLs, notes, personal contacts or unfiltered JSON
enter a chat turn. Preserve missing values independently of explicit zero amounts.
"""
from contextvars import ContextVar
from datetime import date
from decimal import Decimal, InvalidOperation
from http.client import HTTPException, IncompleteRead
import json
import re
from socket import EAI_AGAIN, gaierror
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler, Request

from .quickbooks_limits import CompanyBudget, retry_seconds
from .quickbooks_online import ID, NoRedirect, ORIGINS, invalid_constant, pairs

REPORTS = {
    'ProfitAndLoss': 'Profit and loss', 'BalanceSheet': 'Balance sheet',
    'CashFlow': 'Cash flow', 'TrialBalance': 'Trial balance',
    'AgedReceivables': 'Receivables ageing', 'AgedPayables': 'Payables ageing',
    'AgedReceivableDetail': 'Receivables detail', 'AgedPayableDetail': 'Payables detail',
    'GeneralLedger': 'General ledger', 'TransactionList': 'Transactions',
    'CustomerSales': 'Sales by customer', 'ItemSales': 'Sales by product',
}
TRANSACTIONS = {
    'Invoice': 'Invoices', 'Payment': 'Customer payments', 'Bill': 'Bills', 'BillPayment': 'Bill payments',
    'CreditMemo': 'Credit notes', 'SalesReceipt': 'Sales receipts', 'RefundReceipt': 'Refunds',
    'Estimate': 'Estimates', 'JournalEntry': 'Journal entries', 'Deposit': 'Deposits', 'Purchase': 'Purchases',
    'Transfer': 'Transfers', 'PurchaseOrder': 'Purchase orders', 'VendorCredit': 'Supplier credits',
}
LISTS = {'Account': 'Accounts', 'Customer': 'Customers', 'Vendor': 'Suppliers', 'Item': 'Products and services',
         'Class': 'Classes', 'Department': 'Departments', 'Budget': 'Budgets', 'Attachable': 'Attachments',
         'TaxCode': 'Tax codes', 'TaxRate': 'Tax rates', 'Term': 'Payment terms', 'PaymentMethod': 'Payment methods'}
ENTITIES = {**LISTS, **TRANSACTIONS}
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 2500
PAGE_SIZE = 100
# The year-to-date journal is internal. Interactive lists retain the ordinary page size.
JOURNAL_PAGE_SIZE = 250


class Unavailable(Exception):
    """Only a safe status code may leave this adapter."""

    def __init__(self, status='unavailable', *, reason=None, retry_after_seconds=None):
        super().__init__(status)
        self.reason = reason or status
        self.retry_after_seconds = retry_after_seconds


def clean(value, limit=160):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', ' ', str(value or '')).split())[:limit]


def amount(value):
    if value is None or isinstance(value, bool):
        return None
    text = str(value)
    if not re.fullmatch(r'-?\d{1,24}(?:\.\d{1,12})?', text):
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return format(number, 'f') if number.is_finite() else None


def iso(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d\d-\d\d', value):
        raise ValueError('Expected a calendar date.')
    return date.fromisoformat(value).isoformat()


def _company_url(company, access):
    environment, realm = company
    if (environment not in ORIGINS or not ID.fullmatch(realm) or
            not re.fullmatch(r'[!-~]{1,4096}', access)):
        raise Unavailable('configuration')
    return f'{ORIGINS[environment]}/v3/company/{realm}/'


def _get(company, access, endpoint, params):
    if endpoint not in {'query', *('reports/' + key for key in REPORTS)}:
        raise Unavailable('configuration')
    url = _company_url(company, access) + endpoint + '?' + urlencode({**params, 'minorversion': '75'})
    request = Request(url, headers={'Authorization': 'Bearer ' + access, 'Accept': 'application/json'}, method='GET')
    return _json_response(request)


def _retry_after(headers):
    return any(key.lower() == 'retry-after' for key in headers or {})


# Worker-local socket timeout. Ordinary accounting reads retain the full budget.
read_timeout = ContextVar('quickbooks_read_timeout', default=8)
read_deadline = ContextVar('quickbooks_read_deadline', default=None)


def _remaining(deadline):
    timeout = read_timeout.get()
    if deadline is None:
        return timeout
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise Unavailable('timeout')
    return min(timeout, remaining)


def _json_response(request, *, deadline=None):
    if deadline is None:
        deadline = read_deadline.get()
    # All requests originate from _company_url, including count batches.
    match = re.match(r'https://(sandbox-)?quickbooks\.api\.intuit\.com/v3/company/([0-9]{1,40})/', request.full_url)
    if not match:
        raise Unavailable('configuration')
    company = ('sandbox' if match[1] else 'production', match[2])
    deferred = False
    try:
        with build_opener(ProxyHandler({}), NoRedirect(), CompanyBudget(company,
                lambda delay: Unavailable('rate_limit', retry_after_seconds=delay))).open(request, timeout=_remaining(deadline)) as response:
            deferred = _retry_after(response.headers)
            if response.status != 200 or response.headers.get_content_type() != 'application/json':
                raise Unavailable('unexpected_reply')
            blob = bytearray()
            body_limit = monotonic() + 10
            deadline = min(deadline, body_limit) if deadline is not None else body_limit
            while len(blob) <= MAX_BYTES:
                timeout = _remaining(deadline)
                # HTTPResponse drops fp and may close its socket on the last declared byte.
                sock = getattr(getattr(getattr(response, 'fp', None), 'raw', None), '_sock', None)
                if sock is not None:
                    sock.settimeout(timeout)
                chunk = response.read1(65536)
                if monotonic() >= deadline:
                    raise Unavailable('retry_after' if deferred else 'timeout')
                if not chunk:
                    break
                blob.extend(chunk)
            if len(blob) > MAX_BYTES:
                raise Unavailable('too_large')
            try:
                payload = json.loads(blob.decode('utf-8'), parse_float=Decimal, parse_constant=invalid_constant,
                                     object_pairs_hook=pairs)
            except (InvalidOperation, ValueError, OverflowError, RecursionError):
                raise Unavailable('unexpected_reply', reason='invalid_json') from None
            if not isinstance(payload, dict):
                raise Unavailable('unexpected_reply')
            if 'Fault' in payload:
                raise Unavailable('unexpected_reply', reason='provider_fault')
            return payload
    except HTTPError as error:
        error.close()
        code = {401: 'reconnect', 403: 'not_permitted', 429: 'rate_limit', 400: 'unsupported'}.get(error.code)
        if code in (None, 'unsupported') and _retry_after(error.headers):
            code = 'retry_after'
        elif error.code in (408, 502, 503, 504):
            code = 'transient'
        elif error.code == 500:
            raise Unavailable('unavailable', reason='http_500') from None
        raise Unavailable(code or 'unavailable', retry_after_seconds=retry_seconds(
            error.headers, 60 if error.code == 429 else None)) from None
    except (URLError, TimeoutError, ConnectionError, IncompleteRead, gaierror) as error:
        if deferred:
            raise Unavailable('retry_after') from None
        reason = error.reason if isinstance(error, URLError) else error
        if isinstance(reason, gaierror) and reason.errno == EAI_AGAIN:
            raise Unavailable('unavailable', reason='temporary_dns') from None
        if isinstance(reason, TimeoutError):
            raise Unavailable('timeout') from None
        if isinstance(reason, (ConnectionError, IncompleteRead)):
            raise Unavailable('transient') from None
        raise Unavailable('unavailable') from None
    except (OSError, HTTPException, ValueError, RecursionError):
        raise Unavailable('unavailable') from None


# The Intuit batch endpoint uses POST even for SELECT. Construct it here exclusively
# from predefined count queries. There is no caller-supplied SQL, body or operation.
COUNT_QUERIES = {key: 'select count(*) from ' + key for key in ENTITIES}
COUNT_QUERIES['all_accounts'] = 'select count(*) from Account where Active in (true, false)'
COUNT_BATCH = 9


def batch_counts(company, access, names, *, issues=None, transaction_dates=None):
    """Return a verified count per correlated response. Omitted counts remain unknown."""
    if (not 1 <= len(names) <= COUNT_BATCH or any(type(key) is not str or key not in COUNT_QUERIES for key in names)
            or len(set(names)) != len(names)):
        raise ValueError('Choose a supported group of counts.')
    condition = ''
    if transaction_dates is not None:
        if not isinstance(transaction_dates, tuple) or len(transaction_dates) != 2:
            raise ValueError('Choose two calendar dates.')
        first, last = map(iso, transaction_dates)
        if first > last:
            raise ValueError('Choose a transaction date range.')
        condition = f" where TxnDate >= '{first}' and TxnDate <= '{last}'"
    ids = {'c' + str(index): key for index, key in enumerate(names)}
    body = {'BatchItemRequest': [
        {'bId': tag, 'Query': COUNT_QUERIES[key] + (condition if key in TRANSACTIONS else '')}
        for tag, key in ids.items()
    ]}
    req = Request(_company_url(company, access) + 'batch?minorversion=75',
                  data=json.dumps(body, separators=(',', ':')).encode(), method='POST',
                  headers={'Authorization': 'Bearer ' + access, 'Content-Type': 'application/json',
                           'Accept': 'application/json'})
    rows = _json_response(req).get('BatchItemResponse')
    if not isinstance(rows, list) or len(rows) > len(names):
        raise Unavailable('unexpected_reply', reason='invalid_batch')
    results, seen = {}, set()
    for row in rows:
        tag = row.get('bId') if isinstance(row, dict) else None
        if not isinstance(tag, str) or tag not in ids or tag in seen:
            raise Unavailable('unexpected_reply', reason='batch_correlation')
        seen.add(tag)
        response = row.get('QueryResponse')
        total = response.get('totalCount') if isinstance(response, dict) else None
        if 'Fault' not in row and type(total) is int and total >= 0:
            results[ids[tag]] = total
        elif issues is not None:
            if 'Fault' in row:
                issues[ids[tag]] = 'conflicting_count' if 'QueryResponse' in row else 'batch_fault'
            else:
                issues[ids[tag]] = 'invalid_count'
    return results


def _query(company, access, entity, *, count, start='', end='', offset=1, include_inactive=False, chart=False,
           journal_page=False):
    if entity not in ENTITIES or type(offset) is not int or not 1 <= offset <= 100001:
        raise ValueError('Choose a supported QuickBooks record and page.')
    limit = 1000 if chart and entity == 'Account' else PAGE_SIZE
    if journal_page:
        if entity != 'JournalEntry' or count or not start or not end:
            raise ValueError('Journal pages need a transaction window.')
        limit = JOURNAL_PAGE_SIZE
    sql = ('select count(*) from ' if count else 'select * from ') + entity
    if include_inactive:
        if entity not in {'Account', 'Customer', 'Vendor', 'Item', 'Class', 'Department'}:
            raise ValueError('Active filter unavailable.')
        sql += ' where Active in (true, false)'
    if start or end:
        if entity not in TRANSACTIONS or iso(start) > iso(end):
            raise ValueError('Choose a transaction date range.')
        sql += f" where TxnDate >= '{start}' and TxnDate <= '{end}'"
    if not count:
        if entity in TRANSACTIONS:
            sql += ' order by TxnDate desc'
        sql += f' startposition {offset} maxresults {limit}'
    result = _get(company, access, 'query', {'query': sql}).get('QueryResponse')
    if not isinstance(result, dict):
        raise Unavailable('unexpected_reply')
    if count:
        total = result.get('totalCount')
        if type(total) is not int or total < 0:
            raise Unavailable('unexpected_reply')
        return total
    rows = result.get(entity, [])
    if not isinstance(rows, list) or len(rows) > limit or any(not isinstance(row, dict) for row in rows):
        raise Unavailable('unexpected_reply')
    return rows


def count(company, access, entity, start='', end='', *, include_inactive=False):
    return _query(company, access, entity, count=True, start=start, end=end, include_inactive=include_inactive)


def _ident(value):
    return value if isinstance(value, str) and ID.fullmatch(value) else ''


def _project(entity, row):
    ident = _ident(row.get('Id'))
    result = {'id': ident}
    if entity == 'Attachable':
        meta = row.get('MetaData') or {}
        result.update(name=clean(row.get('FileName')) or 'Untitled attachment', type=clean(row.get('ContentType')),
                      size=row.get('Size') if type(row.get('Size')) is int else None,
                      updated=clean(meta.get('LastUpdatedTime') or meta.get('CreateTime'), 10),
                      linked=sorted({clean((ref.get('EntityRef') or {}).get('type')) for ref in
                                     (row.get('AttachableRef') or []) if isinstance(ref, dict)})[:10])
    elif entity in TRANSACTIONS:
        currency = clean((row.get('CurrencyRef') or {}).get('value'), 3)
        result.update(day=iso(row['TxnDate']), reference=clean(row.get('DocNumber'), 60),
                      currency=currency if re.fullmatch('[A-Z]{3}', currency) else '',
                      amount=amount(row.get('Amount') if entity == 'Transfer' else row.get('TotalAmt')),
                      balance=amount(row.get('Balance')), due=clean(row.get('DueDate'), 10))
        if entity == 'JournalEntry':
            # QuickBooks TotalAmt on a journal is not revenue or cash. Show posting counts only.
            result.update(amount=None, lines=len(row.get('Line') or []))
    else:
        result.update(name=clean(row.get('Name') or row.get('DisplayName') or row.get('FullyQualifiedName')),
                      active=row.get('Active') if type(row.get('Active')) is bool else None,
                      type=clean(row.get('AccountType') or row.get('Type')), code=clean(row.get('AcctNum'), 50))
    return result


def records(company, access, entity, start='', end='', offset=1, *, include_inactive=False):
    try:
        rows = _query(company, access, entity, count=False, start=start, end=end, offset=offset,
                      include_inactive=include_inactive)
        result = [_project(entity, row) for row in rows]
        if start and any(not start <= row['day'] <= end for row in result):
            raise Unavailable('period_mismatch')
        return result
    except (ValueError, TypeError, AttributeError, KeyError):
        raise Unavailable('unexpected_reply') from None


def account_codes(company, access):
    """Use only unique, exact chart IDs. Missing codes, duplicates and unmapped rows stay blank."""
    rows = _query(company, access, 'Account', count=False, include_inactive=True, chart=True)
    codes = {}
    for row in rows:
        key = _ident(row.get('Id'))
        if not key:
            continue
        code = row.get('AcctNum')
        codes[key] = clean(code, 50) if key not in codes and isinstance(code, str) and len(code) <= 50 else ''
    return codes


def _flatten(rows, columns, result, parent='', ancestry='', depth=0, *, accounts=False):
    if not isinstance(rows, list) or depth > 18:
        raise Unavailable('unexpected_reply')
    for row in rows:
        group = clean(row.get('group'), 80)
        section = parent or group
        header = (row.get('Header', {}).get('ColData') or [{}])[0]
        path = clean(header.get('value')) or ancestry
        if row.get('Rows'):
            _flatten(row['Rows'].get('Row', []), columns, result, section, path, depth + 1, accounts=accounts)
        values = row.get('Summary', {}).get('ColData') or row.get('ColData')
        if not values:
            continue
        if len(values) > len(columns) or not all(isinstance(v, dict) for v in values):
            raise Unavailable('unexpected_reply')
        if len(result) >= MAX_ROWS:
            raise Unavailable('too_large')
        cells = []
        for i, (title, kind) in enumerate(columns):
            raw = values[i].get('value') if i < len(values) else None
            if kind == 'Money':
                cells.append(amount(raw))
            elif 'memo' in title.lower() or 'description' in title.lower() or title.lower() == 'name':
                cells.append('')
            else:
                cells.append(clean(raw))
        result.append(dict(group=group, section=section, parent=ancestry, total=bool(row.get('Summary')),
                           label=cells[0], cells=cells, depth=depth))
        if accounts and values and not row.get('Summary'):
            result[-1]['account_id'] = _ident(values[0].get('id'))


def report(company, access, name, start, end):
    if name not in REPORTS or iso(start) > iso(end):
        raise ValueError('Check the report and date range.')
    aged = name.startswith('Aged')
    query = {'report_date': end, 'aging_method': 'Report_Date'} if aged else {'start_date': start, 'end_date': end}
    payload = _get(company, access, 'reports/' + name, query)
    try:
        header = payload['Header']
        if (header['ReportName'] != name or header.get('EndPeriod') != end or
                (not aged and header.get('StartPeriod') != start)):
            raise Unavailable('period_mismatch')
        currency = header.get('Currency')
        if not isinstance(currency, str) or not re.fullmatch('[A-Z]{3}', currency):
            raise Unavailable('currency_missing')
        empty = any(item.get('Name') == 'NoReportData' and str(item.get('Value')).lower() == 'true'
                    for item in header.get('Option', []))
        columns = [(clean(col.get('ColTitle'), 64), clean(col.get('ColType'), 32))
                   for col in payload['Columns']['Column']]
        if not 0 < len(columns) <= 48:
            raise Unavailable('unexpected_reply')
        result = []
        if not empty:
            _flatten(payload['Rows'].get('Row', []), columns, result,
                     accounts=name in ('TrialBalance', 'ProfitAndLoss', 'BalanceSheet', 'CashFlow'))
        return dict(name=name, start='' if aged else start, end=end, basis=clean(header.get('ReportBasis')),
                    currency=currency, columns=columns, rows=result, empty=not result)
    except (ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise Unavailable('unexpected_reply') from None
