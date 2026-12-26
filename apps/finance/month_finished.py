"""A month whose ledger check the Finance Lead approved stays finished (design engineer, 24 Dec 2026, P73; PSL to confirm).

Before the approval nothing changes: Chidi's reading must be recent (F01 `max_age_seconds`, read the same day for the starting records), so
nobody approves old figures. Afterwards time alone, a new version of a Setup rule or a change of staff does not reopen the month. One thing
does: a later complete read of the same month in which QuickBooks' own figures are different."""
import json
from decimal import Decimal

from django.core.exceptions import ValidationError

from apps.core.read_observation import observed_value

from .report_models import ReportLedgerReading


def _amount(value):
    """Canonical amount, preserving the difference between an unknown and a known zero."""
    amount = None if value is None else Decimal(value)
    if amount is None:
        return None
    if amount == 0:
        return '0'
    text = format(amount, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def figures(payload, *, include_empty=False):
    """What the month's read says in money: each account's type, opening, closing and months. Names, numbers and empty accounts are not in it,
    so a renamed account, or one opened later with nothing in this month, is not a change."""
    rows = {}
    for a in payload['accounts']:
        months = [_amount(v) for v in a.get('monthly') or []]
        while months and months[-1] is None:
            months.pop()
        row = (a['type'], _amount(a['opening']), _amount(a['closing']), tuple(months))
        if include_empty or not _empty(row):
            rows[a['id']] = row
    return rows


def _empty(row):
    _, opening, closing, months = row
    return (opening is None and closing is None and not months
            or opening == closing == '0' and all(value == '0' for value in months))


def _same(before, after):
    old = figures(before, include_empty=True)
    new = figures(after, include_empty=True)
    return (all(old[key] == new[key] for key in old.keys() & new.keys())
            and all(_empty(old[key]) for key in old.keys() - new.keys())
            and all(_empty(new[key]) for key in new.keys() - old.keys()))


def reviewed(lineage):
    """The stored read behind a ledger source Chidi made for a whole month, or None for a source a person supplied."""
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
    latest = (ReportLedgerReading.objects.filter(case_id=read.case_id, period=read.period, lane='company', pk__gt=read.pk, payload__complete=True)
              .exclude(payload__has_key='error').order_by('-pk').first())
    return latest if latest and not _same(read.payload, latest.payload) else None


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
                              and _same(approved.payload, read.payload)))
