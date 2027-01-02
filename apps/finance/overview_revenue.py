"""The Overview's revenue figures: received, invoiced, still owed, overdue and signed, per revenue source and in total.

Read only, from current authorised records. Received is verified cash; Invoiced is invoices issued; Still owed is the
issued face less cash applied to it, with overdue split by the invoice due date; Signed is the price of SOWs signed in
the period. A figure that cannot be known is None, never zero. Recognised revenue is not computed here (PSL to confirm)."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core import workbench
from apps.core.models import Case

from . import cash, corrections, signed_billing
from .fixed_charge import preparation_access
from .models import CashAllocation, CashReversal, CashVerification, InvoiceIssue
from .revenue import ZONE
from .rules import amount_text

PERIODS = ('today', '7d', '30d', 'quarter', 'year', 'custom')
MAX_DAYS = 366
# Beyond this many issued invoices a sum would be partial, so no figure is shown.
ISSUE_LIMIT = 1500
CURRENCY = 'NGN'
WEEKS = 5

# Sources the page lists. A new revenue line is one more entry here and one more builder in SOURCES.
SOURCE_ROWS = (
    {'key': 'pm-projects', 'title': 'PM projects', 'subtitle': 'Milestone invoices', 'href': '/clients', 'setup_href': '/setup'},
    {'key': 'baas', 'title': 'BaaS', 'subtitle': 'Banking-as-a-service fees', 'href': None, 'setup_href': '/setup'},
    {'key': 'subscriptions', 'title': 'Product subscriptions', 'subtitle': 'Recurring plans', 'href': None, 'setup_href': '/setup'},
)


class BadPeriod(ValueError):
    pass


def window(period, start, end, today):
    """(first day, last day) of the period and of the same-length period immediately before it."""
    if period not in PERIODS:
        raise BadPeriod('Choose a valid period.')
    if period == 'custom':
        if start is None or end is None:
            raise BadPeriod('Choose a first and last day.')
        first, last = start, end
        if first > last:
            raise BadPeriod('The first day must not be after the last day.')
        if last > today:
            raise BadPeriod('The last day cannot be in the future.')
    else:
        last = today
        first = {'today': today, '7d': today - timedelta(days=6), '30d': today - timedelta(days=29),
                 'quarter': date(today.year, 3 * ((today.month - 1) // 3) + 1, 1), 'year': date(today.year, 1, 1)}[period]
    days = (last - first).days + 1
    if days > MAX_DAYS:
        raise BadPeriod('Choose a period of at most 366 days.')
    before_last = first - timedelta(days=1)
    return first, last, before_last - timedelta(days=days - 1), before_last


def _at(day):
    return datetime.combine(day, time.min, ZONE)


def _local(moment):
    return moment.astimezone(ZONE).date()


def _sum(values):
    with localcontext() as ctx:
        ctx.prec = 512
        return sum(values, Decimal(0))


def _figure(value, previous):
    return {'value': amount_text(value), 'previous': amount_text(previous)}


def _readable_issues(actor, cases, end):
    """(issues this person may read, how many were left out, whether too many to sum, issues in another currency) issued before `end`."""
    issues = list(InvoiceIssue.objects.filter(invoice__case__in=cases, invoice__currency=CURRENCY, created_at__lt=_at(end))
                  .select_related('invoice__preparation__coverage', 'invoice__case').order_by('pk')[:ISSUE_LIMIT + 1])
    other_currency = InvoiceIssue.objects.filter(invoice__case__in=cases, created_at__lt=_at(end)).exclude(invoice__currency=CURRENCY).count()
    limited = len(issues) > ISSUE_LIMIT
    if limited:
        issues = []
    # Per-record access: an invoice this person may not read is left out of every figure.
    readable = []
    for issue in issues:
        try:
            preparation_access(actor, issue.invoice.preparation)
        except (PermissionDenied, ValidationError):
            continue
        readable.append(issue)
    return readable, len(issues) - len(readable), limited, other_currency


def _lots(cases, start, end):
    """Verified cash lots in NGN received from the day `start` up to the day `end` (not included), reversed ones left out."""
    return [lot for lot in CashVerification.objects.filter(receipt__case__in=cases, created_at__gte=_at(start), created_at__lt=_at(end))
            .exclude(pk__in=CashReversal.objects.filter(lot__isnull=False).values('lot_id')).select_related('receipt', 'successor', 'reported_amount')
            if cash.lot_payload(lot).get('currency') == CURRENCY]


def pm_documents(actor, cases, first, last):
    """The invoices issued and the cash received on PM projects from `first` to `last`, as the Overview adds them up: the same
    records and the same rules, listed one by one. A sum that cannot be known (too many invoices) is None, never zero."""
    end = last + timedelta(days=1)
    readable, left_out, limited, other_currency = _readable_issues(actor, cases, end)
    invoices = [i for i in readable if _at(first) <= i.created_at < _at(end)]
    lots = _lots(cases, first, end)
    return {
        'invoiced': None if limited else _sum(i.invoice.amount for i in invoices), 'received': _sum(lot.amount for lot in lots),
        'invoices': [{'reference': i.invoice.reference, 'amount': amount_text(i.invoice.amount), 'day': _local(i.created_at).isoformat()} for i in invoices],
        'payments': [{'reference': f'{lot.receipt.source} {lot.receipt.transaction_ref}', 'amount': amount_text(lot.amount), 'day': _local(lot.created_at).isoformat()} for lot in lots],
        'left_out': left_out, 'other_currency': other_currency, 'limited': limited,
    }


def _pm_projects(actor, cases, first, last, p_first, p_last, as_of):
    """Figures for the PM projects source, or None for a figure that is unknown."""
    from apps.pmo.sow_document import signed_price

    end, p_end = last + timedelta(days=1), p_last + timedelta(days=1)
    readable, left_out, limited, other_currency = _readable_issues(actor, cases, end)
    out = {'workspaces': len(cases), 'other_currency': other_currency, 'limited': limited, 'invoices_left_out': left_out,
           'invoices_sent': None, 'overdue_clients': None, 'clients': None, 'projects': None}
    live = {}
    for row in CashAllocation.objects.filter(issue__in=readable, created_at__lt=_at(end)).filter(
            cashreversal__isnull=True, lot__cashreversal__isnull=True).values('issue_id', 'amount', 'created_at'):
        live.setdefault(row['issue_id'], []).append((row['created_at'], row['amount']))
    faces = {i.pk: corrections.adjusted_face(i) for i in readable}

    def owed_at(day_end):
        """Per invoice issued before day_end: face less cash applied before it; None if any is negative."""
        rows, bad = [], False
        for i in readable:
            if i.created_at >= _at(day_end):
                continue
            open_ = faces[i.pk] - _sum(a for t, a in live.get(i.pk, []) if t < _at(day_end))
            if open_ < 0:
                bad = True
            rows.append((i, open_))
        return rows, bad

    lots = _lots(cases, p_first, end)

    def received(a, b):
        return _sum(l.amount for l in lots if _at(a) <= l.created_at < _at(b))

    def invoiced(a, b):
        return _sum(i.invoice.amount for i in readable if _at(a) <= i.created_at < _at(b))

    def count_invoiced(a, b):
        return sum(1 for i in readable if _at(a) <= i.created_at < _at(b))

    if out['limited']:
        out.update(received=_figure(None, None), invoiced=_figure(None, None), still_owed=_figure(None, None), overdue=_figure(None, None))
    else:
        now_rows, now_bad = owed_at(end)
        before_rows, before_bad = owed_at(p_end)
        owed = None if now_bad else _sum(o for _, o in now_rows)
        owed_before = None if before_bad else _sum(o for _, o in before_rows)
        open_now = [(i, o) for i, o in now_rows if o > 0]
        # Overdue by the invoice's registered due date; one open invoice without a date makes the figure unknown.
        dues = [(signed_billing.due(i.invoice, i), o, i) for i, o in open_now]
        unknown_due = any(d is None for d, _, _ in dues)
        late = [(d, o, i) for d, o, i in dues if d is not None and d <= last]
        out.update(
            received=_figure(received(first, end), received(p_first, p_end)),
            invoiced=_figure(invoiced(first, end), invoiced(p_first, p_end)),
            still_owed=_figure(owed, owed_before),
            overdue=_figure(None if now_bad or unknown_due else _sum(o for _, o, _ in late), None),
            invoices_sent=count_invoiced(first, end),
            overdue_clients=None if now_bad or unknown_due else len({i.invoice.preparation.coverage.customer for _, _, i in late}),
            clients=len({i.invoice.preparation.coverage.customer for i in readable}),
            projects=len({i.invoice.case_id for i in readable}),
        )
    # Signed: the price of the SOW behind each project's signed baseline, dated by the signature.
    from apps.pmo.models import Baseline

    signed_now, signed_before, won, unknown = [], [], 0, False
    # A contract counts from the day the client's signature is recorded. Until the project's baseline is set from it, its price is
    # the signed SOW's own total, as the project's Money page shows it.
    based = set(Baseline.objects.filter(case__in=cases, signed__isnull=False).values_list('case_id', flat=True))
    for case in cases:
        value = None if case.pk in based else signed_billing.record(case)[1]
        if value is None or value['currency'] != CURRENCY:
            continue
        when = date.fromisoformat(value['signed_on'])
        if first <= when <= last:
            signed_now.append(Decimal(value['total']))
            won += 1
        elif p_first <= when <= p_last:
            signed_before.append(Decimal(value['total']))
    for baseline in Baseline.objects.filter(case__in=cases, signed__isnull=False, signed__created_at__gte=_at(p_first),
                                            signed__created_at__lt=_at(end)).select_related('signed'):
        when = _local(baseline.signed.created_at)
        try:
            price = signed_price(actor, baseline.case)
        except (PermissionDenied, ValidationError):
            continue
        if price is None or price['currency'] != CURRENCY:
            unknown = unknown or price is None
            continue
        if first <= when <= last:
            signed_now.append(Decimal(price['total']))
            won += 1
        elif p_first <= when <= p_last:
            signed_before.append(Decimal(price['total']))
    out['signed'] = _figure(None if unknown else _sum(signed_now), None if unknown else _sum(signed_before))
    out['contracts_won'] = None if unknown else won

    # Running totals per day, previous period lined up by day number.
    days = (last - first).days + 1
    series, run_r, run_i, run_p = [], Decimal(0), Decimal(0), Decimal(0)
    for n in range(days):
        day, before = first + timedelta(days=n), p_first + timedelta(days=n)
        run_r += received(day, day + timedelta(days=1))
        run_p += received(before, before + timedelta(days=1))
        run_i += invoiced(day, day + timedelta(days=1)) if not out['limited'] else Decimal(0)
        series.append({'day': day.isoformat(), 'received': amount_text(run_r), 'invoiced': None if out['limited'] else amount_text(run_i),
                       'previous_received': amount_text(run_p)})
    out['series'] = series
    # Received each week: calendar weeks (Monday first), the last one still running.
    monday = last - timedelta(days=last.weekday())
    weekly_lots = [l for l in CashVerification.objects.filter(
        receipt__case__in=cases, created_at__gte=_at(monday - timedelta(weeks=WEEKS - 1)), created_at__lt=_at(end))
        .exclude(pk__in=CashReversal.objects.filter(lot__isnull=False).values('lot_id')).select_related('receipt', 'successor', 'reported_amount')
        if cash.lot_payload(l).get('currency') == CURRENCY]
    weekly = []
    for n in range(WEEKS - 1, -1, -1):
        begin = monday - timedelta(weeks=n)
        weekly.append({'week_start': begin.isoformat(), 'partial': begin + timedelta(days=6) > last,
                       'received': amount_text(_sum(l.amount for l in weekly_lots if _at(begin) <= l.created_at < _at(begin + timedelta(days=7))))})
    out['weekly'] = weekly
    return out


SOURCES = {'pm-projects': _pm_projects}


def read(actor, period, start, end):
    """The revenue block for GET /overview, or None when this person can open no project's money."""
    today = timezone.localdate(timezone=ZONE)
    first, last, p_first, p_last = window(period, start, end, today)
    cases = list(workbench.granted(actor, ['finance.read']).filter(kind='project'))
    if not cases:
        return None
    as_of = timezone.now()
    sources, totals = [], {}
    for row in SOURCE_ROWS:
        build = SOURCES.get(row['key'])
        entry = {**row, 'connected': build is not None, 'figures': None, 'weekly': []}
        if build:
            figures = build(actor, cases, first, last, p_first, p_last, as_of)
            entry['figures'] = {k: v for k, v in figures.items() if k not in ('weekly', 'series')}
            entry['weekly'] = figures['weekly']
            for k in ('received', 'invoiced', 'still_owed', 'overdue', 'signed'):
                totals[k] = _add(totals.get(k), figures[k])
            for k in ('invoices_sent', 'overdue_clients', 'contracts_won', 'workspaces', 'other_currency'):
                totals[k] = figures.get(k) if totals.get(k) is None else (None if figures.get(k) is None else totals[k] + figures[k])
            totals['series'] = figures['series']
        sources.append(entry)
    connected = sum(1 for s in sources if s['connected'])
    return {
        'period': {'key': period, 'from': first.isoformat(), 'to': last.isoformat(), 'days': (last - first).days + 1,
                   'previous_from': p_first.isoformat(), 'previous_to': p_last.isoformat()},
        'as_of': as_of,
        'coverage': {'connected': connected, 'total': len(sources), 'workspaces': totals.get('workspaces') or 0,
                     'other_currency_left_out': totals.get('other_currency') or 0},
        'totals': {k: totals.get(k) for k in ('received', 'invoiced', 'still_owed', 'overdue', 'signed',
                                              'invoices_sent', 'overdue_clients', 'contracts_won')},
        'series': totals.get('series', []),
        'sources': sources,
    }


def _add(a, b):
    """Sum two figures; a figure unknown in either source is unknown in the total."""
    if a is None:
        return b
    return {k: None if a[k] is None or b[k] is None else amount_text(Decimal(a[k]) + Decimal(b[k])) for k in ('value', 'previous')}
