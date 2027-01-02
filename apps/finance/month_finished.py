"""A month whose ledger check the Finance Lead approved stays finished (design engineer, 24 Dec 2026, P73; PSL to confirm).

Before the approval nothing changes: Chidi's complete reading serves until the age the ledger rules allow (F01 `max_age_seconds`), at most 31
days, so nobody approves old figures. Afterwards time alone, a new version of a Setup rule or a change of staff does not reopen the month. One thing
does: a later complete read of the same month in which QuickBooks' own figures are different."""
import json
from copy import copy
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models.fields.json import KeyTransform

from apps.core.read_observation import observed_value

from .report_models import ReportLedgerReading


def _amount(value):
    """An amount as two reads are compared: unknown is zero here, because an account QuickBooks leaves out and one it lists at 0.00 hold the
    same money. Wherever an amount is shown, unknown stays unknown."""
    amount = Decimal(value or '0')
    if amount == 0:
        return '0'
    text = format(amount, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def figures(payload):
    """What the month's read says in money: each account's type, opening, closing and months, by account id. Names, numbers and accounts
    holding nothing are not in it, so a renamed account, or an empty one QuickBooks starts or stops listing, is not a change."""
    rows = {}
    for a in payload['accounts']:
        months = [_amount(v) for v in a.get('monthly') or []]
        while months and months[-1] == '0':
            months.pop()
        row = (a['type'], _amount(a['opening']), _amount(a['closing']), tuple(months))
        if row[1:] != ('0', '0', ()):
            rows[a['id']] = row
    return rows


def same(before, after):
    return figures(before) == figures(after)


def reviewed(lineage):
    """The stored read behind a ledger source Chidi made for a whole month, or None for a source a person supplied."""
    found = observed_value(('month-finished.reviewed', lineage.case_id, lineage.pk), lambda: _reviewed(lineage))
    return copy(found)


def _reviewed(lineage):
    from .month_books import month_reading
    month = month_reading(lineage)
    if not month:
        return None
    try:
        pk = json.loads(month['evidence'].body).get('reading_id')
    except (ValueError, AttributeError):
        return None
    return ReportLedgerReading.objects.filter(case_id=lineage.case_id, pk=pk, period=month['period'], lane='company').first()


def changed_since(read):
    """The month's latest complete read when its figures differ from `read`, else None. A partial or failed read proves nothing either way."""
    found = observed_value(('month-finished.changed', read.case_id, read.period, read.pk), lambda: _changed_since(read))
    return copy(found)


def newer(read):
    """The month's latest complete read made after `read`, else None. A partial or failed read proves nothing either way."""
    # Only the accounts are compared, so only they are loaded: the rest of a read (its sales lines above all) is large.
    return observed_value(('month-finished.newer', read.case_id, read.period, read.pk), lambda: (
        ReportLedgerReading.objects.filter(case_id=read.case_id, period=read.period, lane='company', pk__gt=read.pk, payload__complete=True)
        .exclude(payload__has_key='error').order_by('-pk')
        .annotate(accounts=KeyTransform('accounts', 'payload')).defer('payload').first()))


def _changed_since(read):
    latest = newer(read)
    return latest if latest and not same(read.payload, {'accounts': latest.accounts}) else None


COMPARED = ('accounts', 'issues', 'counts', 'complete', 'lane', 'period')


def compared(read):
    """The parts of a stored read that differences() uses, without the sales lines."""
    def _load():
        row = (ReportLedgerReading.objects.filter(pk=read.pk)
               .annotate(**{f'part_{name}': KeyTransform(name, 'payload') for name in COMPARED})
               .values(*(f'part_{name}' for name in COMPARED)).get())
        return {name: row[f'part_{name}'] for name in COMPARED}
    return observed_value(('month-finished.compared', read.case_id, read.pk), _load)


OWED_OR_EARNED = {'Income', 'Other Income', 'Equity', 'Accounts Payable', 'Credit Card', 'Long Term Liability', 'Other Current Liability'}
KINDS = {'Cost of Goods Sold': 'Cost of sales'}
NOT_BEFORE = 'Not in the approved reading'
NOT_NOW = 'No longer in QuickBooks’ answer'


def _side(data):
    """One read's accounts as a person is shown them: {id: (account, this month, year to date or balance)}. Unknown stays None."""
    from .ledger_schedules import monthly_figures
    from .month_books import PROFIT_TYPES, counted_as_nothing, no_postings
    months, quiet, nothing = monthly_figures(data), no_postings(data), counted_as_nothing(data)
    index = int(data['period'][5:7]) - 1
    rows = {}
    for a in data['accounts']:
        if a['type'] in PROFIT_TYPES:
            cells = months[a['id']]
            month = cells[index][0] if index < len(cells) else '0.00' if a['id'] in quiet else None
            end = '0.00' if a['closing'] is None and a['id'] in nothing else a['closing']
        else:
            month, end = None, a['closing']
        rows[a['id']] = (a, month, end)
    return rows


def _shown(value, kind):
    """The books store debits as positive, so income and what is owed are turned round for reading."""
    if value is None:
        return None
    amount = Decimal(value)
    return format(-amount if kind in OWED_OR_EARNED and amount else amount, 'f')


def _change(what, was, now, kind):
    was, now = _shown(was, kind), _shown(now, kind)
    return {'what': what, 'was': was, 'now': now,
            'difference': None if was is None or now is None else format(Decimal(now) - Decimal(was), 'f')}


def _profit(side, at):
    """The profit for the month (at=1) or the year (at=2): minus the sum of the income and cost accounts; None when one is unknown."""
    from .month_books import PROFIT_TYPES
    values = [row[at] for row in side.values() if row[0]['type'] in PROFIT_TYPES]
    return None if any(v is None for v in values) else -sum((Decimal(v) for v in values), Decimal())


def differences(before, after):
    """What differs between two reads of one month. An account is listed exactly when its figures() row differs, so the list is empty
    exactly when same() is true. Every amount comes from the read itself, never from figures(), which turns a blank into 0."""
    from .month_books import PROFIT_TYPES
    old, new, compare_old, compare_new = _side(before), _side(after), figures(before), figures(after)
    index = int(after['period'][5:7]) - 1
    accounts = []
    for key in compare_old.keys() | compare_new.keys():
        if compare_old.get(key) == compare_new.get(key):
            continue
        was, now = old.get(key), new.get(key)
        account = (now or was)[0]
        kind = account['type']
        changes, notes = [], []
        # an account one read does not list holds nothing there, as figures() reads it
        absent = (None, '0.00', '0.00')
        a, b = was or absent, now or absent
        if was is None:
            notes.append(NOT_BEFORE)
        if now is None:
            notes.append(NOT_NOW)
        if was and now and was[0]['type'] != kind:
            notes.append('Kind of account changed')
        profit = kind in PROFIT_TYPES
        for what, at in (('This month', 1), ('Year to date', 2)) if profit else (('Balance', 2),):
            if (a[at] is None) != (b[at] is None) or (a[at] is not None and _amount(a[at]) != _amount(b[at])):
                changes.append(_change(what, a[at], b[at], kind))
        if was and now:
            if _amount(was[0]['opening']) != _amount(now[0]['opening']):
                notes.append('Opening balance changed')
            months = [[_amount(v) for v in side[0].get('monthly') or []] for side in (was, now)]
            size = max(map(len, months))
            first, second = (row + ['0'] * (size - len(row)) for row in months)
            if any(x != y for n, (x, y) in enumerate(zip(first, second)) if not (profit and n == index)):
                notes.append('An earlier month changed' if profit else 'A month’s figure changed')
        if not changes and not notes:
            notes.append('Its monthly figures changed')
        accounts.append({'name': account.get('name') or '', 'number': account.get('number') or '', 'kind': KINDS.get(kind, kind),
                         'changes': changes, 'notes': notes})
    accounts.sort(key=lambda row: (-max((abs(Decimal(c['difference'] or 0)) for c in row['changes']), default=Decimal(-1)), row['name']))
    profits = []
    for what, at in (('month', 1), ('year', 2)):
        was, now = _profit(old, at), _profit(new, at)
        profits.append({'what': what, 'was': None if was is None else format(was, 'f'), 'now': None if now is None else format(now, 'f'),
                        'difference': None if was is None or now is None else format(now - was, 'f')})
    return {'accounts': accounts, 'profit': profits}


def require_unchanged(lineage):
    from .report_calculations import period_start
    read = reviewed(lineage)
    if read is None:
        raise ValidationError('Chidi’s reading behind this check is not available.')
    if changed_since(read):
        raise ValidationError(f'QuickBooks’ figures for {period_start(read.period).strftime("%B %Y")} changed after this was approved.')


def reopened(work):
    """An approved month whose figures QuickBooks has changed since."""
    from apps.workflows import factory_ledger
    lineage = factory_ledger.lineage(work)
    read = reviewed(lineage) if lineage else None
    return bool(read and changed_since(read))


def finished_read(case, period):
    """The read the Finance Lead approved for the month while the month is still finished, else None."""
    def _load():
        from apps.workflows import factory_ledger
        from .month_hub import work_for
        work = work_for(case, period, 'ledger')
        if work is None or work.status != 'verified':
            return None
        lineage = factory_ledger.lineage(work)
        read = reviewed(lineage) if lineage else None
        return read if read and not changed_since(read) else None
    return observed_value(('month-finished', case.pk, period), _load)


def covers(read):
    """This read is the approved one, or a later one with the same figures."""
    approved = finished_read(read.case, read.period) if read.lane == 'company' else None
    return bool(approved and (approved.pk == read.pk or read.payload.get('complete') and 'error' not in read.payload
                              and same(approved.payload, read.payload)))
