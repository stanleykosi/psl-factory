"""Read a closed month's ledger movements without collecting transaction identities.

A mark represents a date and signed naira amount within a single Finance grant.
Its only purpose is comparison. It cannot identify a bill, customer or receipt.
"""
from collections import Counter, defaultdict
from calendar import monthrange
from datetime import date
import hmac

from . import quickbooks_close as close
from . import quickbooks_reports as qb

COLUMNS = ('tx_date', 'subt_nat_amount', 'rbal_nat_amount')
MALFORMED = (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AttributeError)


def mark(scope, day, delta):
    # The accounting reader and Finance inputs both require exact kobo.
    cents = delta * 100
    close.require(delta.is_finite() and cents == cents.to_integral_value(), 'invalid_amount')
    message = f'finance-debt/v1|{day}|{int(cents)}'.encode()
    return hmac.digest(scope.encode(), message, 'sha256').hex()


def candidates(data):
    return {a['id']: a for a in data['accounts']
            if a['type'] in close.ASSETS - {'Bank'} and a['closing'] is not None and a['opening'] is not None}


def _verified(lines, account, scope, start, through):
    """No implied opening zero. Reconcile each step and both independent cutoffs."""
    close.require(lines)
    opening = lines[0]['ColData']
    close.require(len(opening) == 3 and opening[0]['value'] in ('Beginning Balance', 'Opening Balance'))
    close.require(opening[1].get('value', '') == '')
    balance = close.amount(opening[2]['value'])
    close.require(balance == close.amount(account['opening']))
    result = []
    for line in lines[1:]:
        cells = line['ColData']
        close.require(len(cells) == 3)
        day = qb.iso(cells[0]['value'])
        close.require(start <= day <= through)
        change = close.amount(cells[1]['value'])
        balance += change
        close.require(balance == close.amount(cells[2]['value']))
        result.append(mark(scope, day, change))
    close.require(balance == close.amount(account['closing']))
    # Row order within a day is not a change of evidence. Retain every duplicate.
    return sorted(result)


def extract(raw, data, scope):
    accounts = candidates(data)
    header = raw['Header']
    close.require(header['ReportName'] == 'GeneralLedger' and header['ReportBasis'] == 'Accrual'
                  and header['StartPeriod'] == data['start'] and header['EndPeriod'] == data['through']
                  and header['Currency'] == 'NGN')
    columns = raw['Columns']['Column']
    keys = tuple(m['Value'] for c in columns for m in c.get('MetaData', []) if m.get('Name') == 'ColKey')
    close.require(len(columns) == len(keys) == 3 and keys == COLUMNS)
    groups = defaultdict(list)
    count = 0

    def visit(rows, depth=0):
        nonlocal count
        close.require(isinstance(rows, list) and depth <= 16)
        count += len(rows)
        close.require(count <= qb.MAX_ROWS, 'capacity')
        for row in rows:
            if 'Rows' in row:
                key = row.get('Header', {}).get('ColData', [{}])[0].get('id')
                lines = row['Rows'].get('Row', [])
                if key in accounts:
                    groups[key].append(lines)
                visit(lines, depth + 1)

    visit(raw['Rows']['Row'])
    result = {}
    for key, lists in groups.items():
        if len(lists) != 1:
            continue
        try:
            # Never infer an empty account from an absent section.
            result[key] = _verified(lists[0], accounts[key], scope, data['start'], data['through'])
        except (qb.Unavailable, *MALFORMED):
            # Incomplete detail in one account cannot validate any of its lines.
            continue
    return result


def journal_clues(scope, groups, verified):
    """Keep pointers to the opposite side of a journal, never an inferred allocation.

    A journal may contain many unrelated sales and deposits. Keep each group
    separate and check every control posting against the independent ledger.
    """
    if not verified or sum(len(parts) for _, parts in groups) > qb.MAX_ROWS:
        return []
    observed = defaultdict(Counter)
    pending = []
    for day, parts in groups:
        for positive in (True, False):
            controls = []
            income, bank = set(), set()
            for key, category, signed in parts:
                if (signed > 0) == positive:
                    if key in verified:
                        tag = mark(scope, day, signed)
                        controls.append((key, tag))
                        observed[key][tag] += 1
                elif category in ('Income', 'Bank'):
                    target = income if category == 'Income' else bank
                    target.add(mark(scope, day, -signed))
            if controls and (income or bank):
                pending.append((controls, income, bank))
    eligible = {key for key, counts in observed.items() if counts <= Counter(verified[key])}
    result = []
    for controls, income, bank in pending:
        links = sorted([key, tag] for key, tag in controls if key in eligible)
        if links:
            result.append(dict(controls=links, income=sorted(income), bank=sorted(bank)))
    # Reordering journals or their descriptions must not invalidate evidence.
    return sorted(result, key=lambda row: (row['controls'], row['income'], row['bank']))


def capture(company, token, scope, period, today):
    """Collect the ledger and reuse balanced journal lines from the same read."""
    groups = []
    data = close.capture(company, token, period, 'receivables', today, groups=groups)
    if data['complete']:
        verified = read(company, token, scope, data)
        data['movement_marks'] = verified
        clues = journal_clues(scope, groups, verified)
        if clues:
            data['movement_clues'] = clues
    return data


def read(company, token, scope, data):
    """One extra GET in the authorised worker. No names, descriptions or documents."""
    if data.get('lane') != 'receivables' or not data.get('complete'):
        return {}
    try:
        ids = sorted(candidates(data))
        if (not ids or len(ids) > 100 or any(not qb.ID.fullmatch(k) for k in ids)
                or len(','.join(ids)) > 1200):
            return {}
        start = date.fromisoformat(data['start'])
        last = start.replace(day=monthrange(start.year, start.month)[1])
        close.require(start.day == 1 and data['period'] == data['start'][:7] and data['through'] == last.isoformat())
        raw = qb._get(company, token, 'reports/GeneralLedger', {
            'account': ','.join(ids), 'columns': ','.join(COLUMNS), 'accounting_method': 'Accrual',
            'start_date': data['start'], 'end_date': data['through'],
        })
        return extract(raw, data, scope)
    except qb.Unavailable as exc:
        if str(exc) in ('not_permitted', 'reconnect', 'rate_limit'):
            raise
    except MALFORMED:
        pass
    return {}
