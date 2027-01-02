"""Role-scoped scheduled executive, PMO, and Finance briefings derived from current authorised records."""
from datetime import datetime, time, timedelta

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.core.design_views import discoverable_work
from apps.documents.contracts import digest
from apps.finance import month_hub, overview_revenue, reports, revenue
from apps.finance.models import FinanceMonthWork, ForecastScenario
from apps.finance.report_models import ReportEdition
from apps.identity.factory_access import project_cases
from apps.identity.role_work import workspace_positions


def _week_anchor(now):
    local_day = timezone.localdate(now)
    monday = local_day - timedelta(days=local_day.weekday())
    anchor = timezone.make_aware(datetime.combine(monday, time(8, 0)), timezone.get_current_timezone())
    return monday, anchor


def _naira_short(raw):
    if raw is None:
        return 'Not available'
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return 'Not available'
    abs_val = abs(val)
    if abs_val >= 1_000_000_000:
        return f'₦{val / 1_000_000_000:.1f}B'
    if abs_val >= 1_000_000:
        return f'₦{val / 1_000_000:.1f}M'
    if abs_val >= 1_000:
        return f'₦{val / 1_000:.0f}K'
    return f'₦{val:,.0f}'


def _role_flags(actor, *, include_synthetic=False):
    from apps.identity.team_models import StaffMembership
    qs = StaffMembership.objects.filter(user=actor, active=True)
    if not include_synthetic:
        qs = qs.filter(case__synthetic=False)
    rows = list(qs.values_list('role', 'mode'))
    roles = {role for role, _ in rows}
    lead_roles = {role for role, mode in rows if mode in ('lead', 'administrator')}
    return {
        'executive': 'ceo' in roles or 'admin' in lead_roles,
        'pmo_lead': 'pmo-lead' in lead_roles,
        'finance_lead': 'finance-lead' in lead_roles,
    }


def _revenue_summary(actor):
    try:
        data = overview_revenue.read(actor, '30d', None, None)
    except (overview_revenue.BadPeriod, PermissionDenied):
        return None
    if not data:
        return None
    totals = data.get('totals') or {}
    received = (totals.get('received') or {}).get('value')
    invoiced = (totals.get('invoiced') or {}).get('value')
    still_owed = (totals.get('still_owed') or {}).get('value')
    parts = []
    if still_owed is not None:
        parts.append(f'Still owed {_naira_short(still_owed)}')
    if received is not None:
        parts.append(f'Received (30d) {_naira_short(received)}')
    elif invoiced is not None:
        parts.append(f'Invoiced (30d) {_naira_short(invoiced)}')
    return ' · '.join(parts) if parts else None


# Engineering proposal, not a PSL rule: a month is closed once these reports are finished for it (the receivables report has no
# work to finish). The next month's reminder takes over on the 25th either way.
CLOSE_REPORTS = ('accounts', 'units', 'forecast')


def _month_closed(actor, period, *, include_synthetic=False):
    """Every workspace with any of these reports for the month has all of them finished. One workspace never makes up for another.

    As on the monthly page, a saved report version decides for Management accounts and the Business-unit report, and the work where
    none is saved. The forecast is finished when its work is, found as that page finds it: by its link to the month, or else by the month on
    its own record. Sample workspaces never decide for a real one."""
    cases = revenue.finance_cases(actor)
    if not include_synthetic:
        cases = cases.filter(synthetic=False)
    works = FinanceMonthWork.objects.filter(case__in=cases, period=period, input__in=CLOSE_REPORTS)
    finished = {(case, key): state == 'verified' for case, key, state in works.values_list('case_id', 'input', 'work__status')}
    for case in cases.filter(pk__in=ForecastScenario.objects.values('case')).exclude(pk__in=[pk for pk, key in finished if key == 'forecast']):
        work = month_hub.work_for(case, period, 'forecast')
        if work:
            finished[(case.pk, 'forecast')] = work.status == 'verified'
    saved = ReportEdition.objects.filter(case__in=cases, period=period, kind__in=('accounts', 'units')).order_by(
        'version').defer('result').prefetch_related('actions')
    # Oldest first, so the current version of each report is the one that stays.
    finished.update({(row.case_id, row.kind): reports.status(row) == 'approved' for row in saved})
    return bool(finished) and all(finished.get((case, key)) for case, _ in finished for key in CLOSE_REPORTS)


def scheduled_alerts(actor, *, now=None, include_synthetic=False):
    """Return role-scoped scheduled weekly briefings and month-end nudges for the Notifications inbox."""
    if actor is None or not getattr(actor, 'is_authenticated', False) or not getattr(actor, 'is_active', False):
        return []
    flags = _role_flags(actor, include_synthetic=include_synthetic)
    if not any(flags.values()):
        return []

    now = now or timezone.now()
    local_day = timezone.localdate(now)
    monday, anchor = _week_anchor(now)
    week_label = f'Week of {monday.strftime("%d %b %Y")}'
    open_work = discoverable_work(actor).exclude(status__in=['verified', 'cancelled'])
    open_count = open_work.count()
    waiting_count = open_work.filter(status__in=['waiting', 'held']).count()
    projects_count = project_cases(actor).count()

    rows = []

    if flags['executive']:
        money_note = _revenue_summary(actor)
        parts = [
            f'{projects_count} active project{"s" if projects_count != 1 else ""}',
            f'{open_count} open work',
            f'{waiting_count} waiting on people',
        ]
        if money_note:
            parts.append(money_note)
        rows.append({
            'key': digest(['scheduled_briefing', 'executive', actor.pk, monday.isoformat()]),
            'label': 'Your weekly company summary is ready',
            'subject': week_label,
            'detail': ' · '.join(parts),
            'url': '/overview',
            'api_url': '/api/v1/overview',
            'target_kind': 'scheduled_briefing',
            'group': 'update',
            'at': anchor,
        })

    if flags['pmo_lead']:
        rows.append({
            'key': digest(['scheduled_briefing', 'pmo_lead', actor.pk, monday.isoformat()]),
            'label': 'Your weekly project summary is ready',
            'subject': week_label,
            'detail': (
                f'{projects_count} active project{"s" if projects_count != 1 else ""} · '
                f'{open_count} open work · {waiting_count} waiting. Ask Tola for the full breakdown.'
            ),
            'url': '/assistant?agent=tola',
            'api_url': None,
            'agent': 'tola',
            'target_kind': 'scheduled_briefing',
            'group': 'update',
            'at': anchor,
        })

    if flags['finance_lead']:
        money_note = _revenue_summary(actor)
        detail = (f'{money_note} · ' if money_note else '') + (
            f'{open_count} open Finance work · {waiting_count} waiting. Ask Chidi how the month-end close stands.'
        )
        rows.append({
            'key': digest(['scheduled_briefing', 'finance_lead', actor.pk, monday.isoformat()]),
            'label': 'Your weekly Finance summary is ready',
            'subject': week_label,
            'detail': detail,
            'url': '/assistant?agent=chidi',
            'api_url': None,
            'agent': 'chidi',
            'target_kind': 'scheduled_briefing',
            'group': 'update',
            'at': anchor,
        })

        # The month-end reminder starts on the 25th and stays into the next month until the close is done.
        closing = local_day if local_day.day >= 25 else local_day.replace(day=1) - timedelta(days=1)
        month_key = closing.strftime('%Y-%m')
        if not _month_closed(actor, month_key, include_synthetic=include_synthetic):
            month_label = closing.strftime('%B %Y')
            nudge_at = timezone.make_aware(
                datetime.combine(closing.replace(day=25), time(8, 0)),
                timezone.get_current_timezone(),
            )
            rows.append({
                'key': digest(['month_end_close_nudge', actor.pk, month_key]),
                'label': f'Month end for {month_label} needs closing',
                'subject': month_label,
                'detail': 'Check the four monthly reports and anything still missing.',
                'url': f'/finance/reports?period={month_key}',   # the page that lists the four reports and what is missing
                'api_url': None,
                'target_kind': 'month_end_nudge',
                'group': 'action',
                'at': nudge_at,
            })

    return rows
