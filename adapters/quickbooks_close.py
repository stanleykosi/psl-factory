"""Read PSL's closed-period ledger. The provider is never a target for writes.

Account ids, not display names or line order, join the trial balances and
income statement. Keep debit-positive books until a Finance mapping is applied.
Only the Finance Lead can see a projected account. No journal memo, personal
details, raw response or token is persisted by this adapter.
"""
import calendar
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal, localcontext

from . import quickbooks_reports as qb
from .quickbooks_sales import Sales

ASSETS = {'Accounts Receivable', 'Bank', 'Fixed Asset', 'Other Asset', 'Other Current Asset'}
DEBTS = {'Accounts Payable', 'Credit Card', 'Long Term Liability', 'Other Current Liability'}
REVENUE = {'Income', 'Other Income'}
EXPENSES = {'Expense', 'Other Expense', 'Cost of Goods Sold'}
PROFIT = REVENUE | EXPENSES
CAPACITY = 1000


def require(condition, code='unexpected_reply'):
    if not condition:
        raise qb.Unavailable(code)


def amount(raw):
    value = qb.amount(raw)
    require(value is not None, 'invalid_amount')
    number = Decimal(value)
    require(abs(number) < 10**16 and number == number.quantize(Decimal('.01')), 'invalid_amount')
    return number


def string(number):
    return None if number is None else format(number, '.2f')


def value(column):
    # Intuit explicitly supplies "" for the unused side of a trial-balance
    # pair and for inactive months. An absent key or null is not an empty cell.
    require('value' in column and column['value'] is not None)
    return amount(column['value']) if column['value'] != '' else None


def rows(report):
    def visit(items, depth):
        require(depth <= 16 and isinstance(items, list))
        for row in items:
            if 'ColData' in row:
                require(isinstance(row['ColData'], list))
                yield row['ColData']
            if 'Rows' in row:
                yield from visit(row['Rows'].get('Row', []), depth + 1)
    return visit(report['Rows'].get('Row', []), 0)


def statement(company, token, name, start, end, *, monthly=False):
    params = dict(start_date=start.isoformat(), end_date=end.isoformat(), accounting_method='Accrual')
    if monthly:
        params['summarize_column_by'] = 'Month'
    data = qb._get(company, token, 'reports/' + name, params)
    header = data['Header']
    require(header['ReportName'] == name and header.get('StartPeriod') == params['start_date']
            and header.get('EndPeriod') == params['end_date'], 'period_mismatch')
    require(header.get('Currency') == 'NGN', 'wrong_currency')
    if name != 'CashFlow' or header.get('ReportBasis'):
        require(header.get('ReportBasis') == 'Accrual', 'wrong_basis')
    require(not any(o.get('Name') == 'NoReportData' and str(o.get('Value')).lower() == 'true'
                    for o in header.get('Option', [])), 'no_data')
    return data


def trial_balance(data):
    columns = data['Columns']['Column']
    require([c['ColType'] for c in columns] == ['Account', 'Money', 'Money']
            and [c.get('ColTitle') for c in columns[1:]] == ['Debit', 'Credit'])
    amounts = {}
    debit = credit = Decimal(0)
    for cells in rows(data):
        require(len(cells) == 3)
        key = cells[0]['id']
        require(key and key not in amounts and len(amounts) < CAPACITY)
        dr, cr = map(value, cells[1:])
        require(dr is not None or cr is not None, 'invalid_amount')
        require(not (dr and cr) and (dr or 0) >= 0 and (cr or 0) >= 0, 'invalid_amount')
        debit += dr or 0
        credit += cr or 0
        amounts[key] = (dr or Decimal(0)) - (cr or Decimal(0))
    require(amounts and debit == credit, 'unbalanced')
    totals = [r['Summary']['ColData'] for r in data['Rows']['Row'] if r.get('group') == 'GrandTotal']
    require(len(totals) == 1 and len(totals[0]) == 3
            and [value(c) for c in totals[0][1:]] == [debit, credit], 'unbalanced')
    return amounts


def monthly_results(data, start, end, chart, balances):
    columns = data['Columns']['Column']
    require(len(columns) == end.month + 2 and columns[0]['ColType'] == 'Account'
            and all(c['ColType'] == 'Money' for c in columns[1:]))
    for i, column in enumerate(columns[1:-1], 1):
        meta = {x['Name']: x['Value'] for x in column['MetaData']}
        first = start.replace(month=i)
        last = first.replace(day=calendar.monthrange(first.year, i)[1])
        require(meta.get('StartDate') == first.isoformat()
                and meta.get('EndDate') == min(last, end).isoformat(), 'period_mismatch')
    result = {}
    for cells in rows(data):
        require(len(cells) == len(columns))
        key = cells[0]['id']
        require(key in chart and key not in result and chart[key]['type'] in PROFIT, 'unknown_account')
        months = [value(c) for c in cells[1:-1]]
        ytd = value(cells[-1])
        # A blank is deliberate inactivity only inside a returned account row
        # with a stated total reconciled both across months and to the ledger.
        require(ytd is not None and sum(x for x in months if x is not None) == ytd, 'monthly_difference')
        sign = -1 if chart[key]['type'] in REVENUE else 1
        require(balances.get(key) == sign * ytd, 'ledger_difference')
        result[key] = [string(sign * x) if x is not None else None for x in months]
    require(result and not any(n and chart[k]['type'] in PROFIT and k not in result
                               for k, n in balances.items()), 'ledger_difference')
    return result


def chart_of_accounts(company, token):
    count = qb.count(company, token, 'Account', include_inactive=True)
    require(0 < count <= CAPACITY, 'capacity')
    accounts = qb._query(company, token, 'Account', count=False, include_inactive=True, chart=True)
    require(len(accounts) == count, 'partial')
    data = {}
    for row in accounts:
        key = row['Id']
        name = qb.clean(row.get('Name'), 120)
        number = str(row.get('AcctNum') or '').strip()
        require(isinstance(key, str) and qb.ID.fullmatch(key) and key not in data and name
                and len(number) <= 50 and qb.clean(number) == number and row.get('AccountType'))
        data[key] = dict(id=key, name=name, number=number, type=qb.clean(row['AccountType'], 48))
    numbers = Counter(r['number'] for r in data.values())
    for item in data.values():
        item['unique'] = bool(item['number'] and numbers[item['number']] == 1)
    return data


def journal_entries(company, token, first, last, count, *, annual=False):
    """Accept the full counted window once. Never combine incomplete or repeated pages."""
    require(type(count) is int and 0 <= count <= CAPACITY, 'capacity')
    entries = {}
    large = annual and count > qb.PAGE_SIZE

    def page(offset, size):
        return qb._query(company, token, 'JournalEntry', count=False, start=first, end=last,
                         offset=offset, journal_page=size == qb.JOURNAL_PAGE_SIZE)

    # The annual count fixes the offsets. Overlap one adjacent page with the
    # current request, then validate and consume them strictly in offset order.
    # Keep the smaller-page fallback at the first unconsumed entry.
    with ThreadPoolExecutor(max_workers=1) as ahead:
        while len(entries) < count:
            size = qb.JOURNAL_PAGE_SIZE if large else qb.PAGE_SIZE
            offset = len(entries) + 1
            pending = ahead.submit(page, offset + size, size) if annual and offset + size <= count else None
            try:
                for future in ([None, pending] if pending else [None]):
                    raw = future.result() if future else page(offset, size)
                    require(len(raw) == min(size, count - len(entries)), 'partial')
                    for item in raw:
                        key = item['Id']
                        require(key and key not in entries and first <= qb.iso(item['TxnDate']) <= last, 'partial')
                        require(item.get('CurrencyRef', {}).get('value', 'NGN') == 'NGN', 'wrong_currency')
                        entries[key] = item
            except qb.Unavailable as exc:
                if not large or str(exc) != 'too_large':
                    raise
                # A large first page can fail while the second request is
                # already in flight. Never hide a concurrent auth or rate error.
                if pending and not pending.cancel():
                    try:
                        pending.result()
                    except qb.Unavailable as other:
                        if str(other) != 'too_large':
                            raise
                large = False
    require(len(entries) == count, 'partial')
    return entries


def year_entries(company, token, through):
    first, last = through.replace(month=1, day=1).isoformat(), through.isoformat()
    count = qb.count(company, token, 'JournalEntry', first, last)
    return journal_entries(company, token, first, last, count, annual=True)


def journal_profile(entries, chart, *, sales=None, groups=None):
    """Summarise references and debit/credit movement. Never infer a customer from a memo."""
    coverage = Counter(lines=0, customer=0, classified=0)
    collected = []
    movements = defaultdict(lambda: [0, Decimal(0), Decimal(0)])
    for entry in entries.values():
        parts = []
        net = Decimal(0)
        seen = False
        for line in entry['Line']:
            if line['DetailType'] != 'JournalEntryLineDetail':
                require(not line.get('Amount'))
                continue
            detail = line['JournalEntryLineDetail']
            key, side = detail['AccountRef']['value'], detail['PostingType']
            require(key in chart and side in ('Debit', 'Credit'))
            n = amount(line['Amount'])
            require(n >= 0, 'invalid_amount')
            signed = n if side == 'Debit' else -n
            net += signed
            if groups is not None and n and chart[key]['type'] in ASSETS | {'Income'}:
                parts.append((key, chart[key]['type'], signed))
            if sales is not None and chart[key]['type']=='Income':
                sales.collect(entry, line, key, n if side == 'Credit' else -n)
            movement = movements[key]
            movement[0] += 1
            movement[1 if side == 'Debit' else 2] += n
            coverage['lines'] += 1
            if detail.get('Entity', {}).get('Type') == 'Customer':
                coverage['customer'] += 1
            if detail.get('ClassRef') or detail.get('DepartmentRef'):
                coverage['classified'] += 1
            seen = True
        require(seen and net == 0, 'unbalanced')
        if parts:
            collected.append((entry['TxnDate'],parts))
    # A partial or unbalanced set must never yield a clue.
    if groups is not None:
        groups.extend(collected)
    return dict(coverage), {key: dict(entries=count, debits=string(dr), credits=string(cr))
                            for key, (count, dr, cr) in movements.items()}


def sales_schedule(company, token, through, chart, months, *, descriptions=False, entries=None):
    """Separate optional projection. Missing journals never invalidate the core ledger."""
    with localcontext() as context:
        context.prec = 48
        if entries is None:
            entries = year_entries(company, token, through)
        sales = Sales(descriptions=descriptions)
        journal_profile(entries, chart, sales=sales)
        return sales.reconcile(chart,months,through), sales.notes


def sales_descriptions(company, token, data):
    """Re-read only on an authorised worksheet request. Return no notes on drift."""
    try:
        chart = chart_of_accounts(company,token)
        months = {}
        for row in data['accounts']:
            if row['type']=='Income' and row['monthly']:
                account = chart[row['id']]
                require(all(account[k] == row[k] for k in ('type','number','unique')), 'partial')
                months[row['id']] = row['monthly']
        items, notes = sales_schedule(company,token,date.fromisoformat(data['through']),
                                      chart,months,descriptions=True)
        require(items == data['sales'], 'partial')
        return notes
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError) as exc:
        raise qb.Unavailable('partial') from exc


def age(company, token, through):
    ledger = qb.report(company, token, 'AgedReceivableDetail', through, through)
    require(ledger['currency'] == 'NGN', 'wrong_currency')
    return len([x for x in ledger['rows'] if not x['total']])


def control_totals(report, names):
    """Read typed report groups only. Ignore localised captions and account labels."""
    columns = report['Columns']['Column']
    require([c['ColType'] for c in columns] == ['Account', 'Money'])
    values = {}

    def collect_rows(items, depth=0):
        require(depth <= 16 and isinstance(items, list))
        for row in items:
            key = row.get('group')
            if key in names:
                require(key not in values, 'duplicate_section')
                cells = row['ColData'] if 'ColData' in row else row['Summary']['ColData']
                require(len(cells) == 2)
                values[key] = value(cells[1])
            if 'Rows' in row:
                collect_rows(row['Rows'].get('Row', []), depth+1)

    collect_rows(report['Rows']['Row'])
    return {alias: values.get(group) for group,alias in names.items()}


def controls(reports, chart, closing, previous):
    """Reconcile independent reports. A provider subtotal isn't a schedule or a forecast."""
    data, checks = {}, {}
    def balance(types, accounts=closing):
        values = [amount for key,amount in accounts.items() if chart[key]['type'] in types]
        return sum(values) if values else None

    def check(name, value, *parts):
        if value is None or any(item is None for item in parts):
            checks[name] = None
        else:
            checks[name] = value == sum(parts)

    income = balance(PROFIT)
    profit = -income if income is not None else None
    if 'balance' in reports:
        bs = control_totals(reports['balance'], {
            'TotalAssets':'assets','TotalLiabilitiesAndEquity':'other_side',
            'BankAccounts':'banks','NetIncome':'result','FixedAssets':'fixed_assets'})
        check('balanced', bs['assets'], bs['other_side'])
        check('assets', bs['assets'], balance(ASSETS))
        check('banks', bs['banks'], balance({'Bank'}))
        check('result', bs['result'], profit)
        data.update(bs)
    if 'cash' in reports:
        cf = control_totals(reports['cash'], {
            'NetIncome':'earnings','OperatingActivities':'operating',
            'InvestingActivities':'investing','FinancingActivities':'financing',
            'CashIncrease':'movement','BeginningCash':'opening','EndingCash':'closing'})
        check('earnings', cf['earnings'], profit)
        check('movement', cf['movement'], cf['operating'], cf['investing'], cf['financing'])
        check('bridge', cf['closing'], cf['opening'], cf['movement'])
        check('opening', cf['opening'], balance({'Bank'}, previous))
        check('closing', cf['closing'], balance({'Bank'}))
        data.update(cf)
    return dict(values={k:string(v) for k,v in data.items()}, checks=checks)


def company_counts(company, token, optional, start, end):
    """One correlated read for activity in the month and the undated list counts."""
    dates = (start.isoformat(), end.isoformat())
    try:
        counts = qb.batch_counts(company, token, list(optional), transaction_dates=dates)
    except qb.Unavailable as exc:
        if str(exc) not in ('unexpected_reply', 'too_large'):
            raise
        counts = {}
    issues = {}
    for name, dated in optional.items():
        if name in counts:
            continue
        try:
            counts[name] = qb.count(company, token, name, *(dates if dated else ()))
        except qb.Unavailable as exc:
            if str(exc) in ('reconnect', 'not_permitted', 'rate_limit', 'retry_after'):
                raise
            issues[name] = str(exc)
    return counts, issues


def collect(company, token, period, lane, today, *, groups=None):
    """One reporting cut. A partial month must never be described as a month end."""
    require(lane in ('company', 'receivables', 'forecast'))
    begin = date.fromisoformat(period + '-01')
    end = begin - timedelta(days=1) if lane == 'forecast' else begin.replace(
        day=calendar.monthrange(begin.year, begin.month)[1])
    through = min(end, today)
    require(begin <= today or lane == 'forecast' and through == end, 'future_period')
    start = through.replace(month=1, day=1)
    month = through.replace(day=1)
    opening = (start if lane == 'company' else month) - timedelta(days=1)
    jobs = {
        'chart': lambda: chart_of_accounts(company, token),
        'closing': lambda: statement(company, token, 'TrialBalance', start, through),
    }
    if lane == 'company':
        # Read-only, independent of the chart. Reconcile below only when both
        # the complete journal set and matching signed amounts are available.
        jobs['year'] = lambda: year_entries(company, token, through)
    if lane != 'forecast':
        jobs['opening'] = lambda: statement(company, token, 'TrialBalance', opening.replace(month=1, day=1), opening)
    if lane == 'company':
        jobs['income'] = lambda: statement(company, token, 'ProfitAndLoss', start, through, monthly=True)
        jobs['balance'] = lambda: statement(company, token, 'BalanceSheet', start, through)
        jobs['cash'] = lambda: statement(company, token, 'CashFlow', start, through)
    optional = {'JournalEntry': True, 'Deposit': True, 'Transfer': True, 'Purchase': True}
    if lane == 'company':
        optional.update(Class=False, Department=False, Budget=False)
    if lane == 'receivables':
        optional.update(Invoice=True, Payment=True, CreditMemo=True)
    if lane == 'forecast':
        optional.update(Bill=True, BillPayment=True, Payment=True)
    if lane == 'company':
        jobs['company_counts'] = lambda: company_counts(company, token, optional, month, through)
    else:
        for entity, dated in optional.items():
            args = (month.isoformat(), through.isoformat()) if dated else ()
            jobs[entity] = lambda entity=entity, args=args: qb.count(company, token, entity, *args)
    if lane == 'receivables':
        jobs['ageRows'] = lambda: age(company, token, through.isoformat())
    counts, issues, result = {}, {}, {}
    annual = None
    with ThreadPoolExecutor(max_workers=3) as pool:
        reads = {key: pool.submit(task) for key, task in jobs.items()}
        for key, read in reads.items():
            if key == 'year':
                try:
                    annual = read.result()
                except qb.Unavailable as exc:
                    if str(exc) in ('reconnect', 'not_permitted', 'rate_limit', 'retry_after'):
                        raise
                    issues['sales'] = 'unavailable'
                except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError):
                    issues['sales'] = 'unavailable'
            elif key == 'company_counts':
                try:
                    activity, missing = read.result()
                    counts.update(activity)
                    issues.update(missing)
                except qb.Unavailable as exc:
                    if str(exc) in ('reconnect', 'not_permitted', 'rate_limit', 'retry_after'):
                        raise
                    issues.update(dict.fromkeys(optional, str(exc)))
            elif key in optional or key in ('ageRows', 'balance', 'cash'):
                try:
                    (result if key in ('balance', 'cash') else counts)[key] = read.result()
                except qb.Unavailable as exc:
                    if str(exc) in ('reconnect', 'not_permitted', 'rate_limit'):
                        raise
                    issues[key] = str(exc)
            else:
                result[key] = read.result()
    chart = result['chart']
    closing = trial_balance(result['closing'])
    previous = trial_balance(result['opening']) if 'opening' in result else {}
    keys = set(previous) | set(closing)
    require(keys <= set(chart), 'unknown_account')
    months = monthly_results(result['income'], start, through, chart, closing) if 'income' in result else {}
    movements = {}
    if counts.get('JournalEntry') and lane != 'forecast':
        try:
            entries = journal_entries(company, token, month.isoformat(), through.isoformat(), counts['JournalEntry'])
            review = groups if lane == 'receivables' and end < today else None
            coverage, movements = journal_profile(entries, chart, groups=review)
            counts.update(coverage)
        except qb.Unavailable as exc:
            if str(exc) in ('reconnect', 'not_permitted', 'rate_limit'):
                raise
            issues['journal'] = str(exc)
    counts.update(accounts=len(chart), trial=len(closing))
    if months:
        counts['profit'] = len(months)
    items = []
    for key in sorted(keys, key=lambda k: (chart[k]['number'], k)):
        account = chart[key]
        if lane == 'forecast' and account['type'] != 'Bank':
            continue
        if lane == 'receivables' and account['type'] not in ASSETS:
            continue
        if lane == 'company' and account['type'] in PROFIT and key not in months and not previous.get(key):
            continue
        items.append(dict(**account, opening=string(previous.get(key)), closing=string(closing.get(key)),
                          monthly=months.get(key, []), journal=movements.get(key)))
    result_set = dict(period=period, lane=lane, through=through.isoformat(), start=month.isoformat(),
                      complete=through == end and end < today, accounts=items, counts=counts, issues=issues)
    if lane == 'company':
        try:
            if annual is not None:
                result_set['sales'], _ = sales_schedule(company, token, through, chart, months, entries=annual)
        except qb.Unavailable as exc:
            if str(exc) in ('reconnect','not_permitted','rate_limit'):
                raise
            issues['sales'] = 'unavailable'
        except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError):
            issues['sales'] = 'unavailable'
        try:
            result_set['controls'] = controls(result, chart, closing, previous)
        except (qb.Unavailable, KeyError, TypeError, ValueError, IndexError, AttributeError, ArithmeticError):
            issues['controls'] = 'unavailable'
    return result_set


def capture(company, token, period, lane, today, *, groups=None):
    try:
        with localcontext() as ctx:
            ctx.prec = 48
            return collect(company, token, period, lane, today, groups=groups)
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError, RecursionError):
        raise qb.Unavailable('unexpected_reply') from None
