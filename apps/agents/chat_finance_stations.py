"""Private, revision-bound forms for business-unit and payroll runs."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import bu_stations, payroll_sources, payroll_stations
from apps.documents.contracts import digest
from apps.workflows.models import FactoryWork
from .chat_line_tools import Unavailable, cache_read, invoke
from .chat_types import Reply, money

OPEN = re.compile(r'(?:please )?(?:show |open |check )?(payroll|bu|business[ -]unit) stations? (?:for )?(?:work )?#?([1-9]\d{0,15})', re.I)
CONFIRM = 'Confirm station action'
APIS = {'Payroll': payroll_stations, 'BU': bu_stations}
OPTIONS = {
    'Payroll': {'Hand over combined files': ('hand_on', 'combine'), 'Hand over match': ('hand_on', 'match'),
                'Remind reviewer': ('remind',), 'Acknowledge receipt': ('receive',), 'Publish totals': ('publish',),
                'Use approved totals': ('save', 'bu_costs', 'approved_totals'),
                'Wait for publication': ('save', 'bu_costs', 'wait_for_publishing'),
                'Save cost pool': ('save', 'other_costs')},
    'BU': {'Approve sources': ('approve_sources',), 'Calculate totals': ('calculate',),
           'Send back': ('send_back',), 'Approve report': ('review_report', 'approve'),
           'Return report': ('review_report', 'return'), 'Publish report': ('publish',),
           'Acknowledge receipt': ('receive',), 'Hold comparison': ('save', 'ytd', 'held'),
           'Draft straight line': ('save', 'ytd', 'straight_line'), 'Save chart points': ('save', 'chart'),
           'Request scope change': ('save', 'scope')},
}
for options in OPTIONS.values():
    options.update({'Approve review': ('decide', 'approve'), 'Return review': ('decide', 'return')})


def matches(question, state):
    q = question.strip().rstrip('?.')
    return bool(OPEN.fullmatch(q) or state.get('station') in APIS and q.split(':', 1)[0].lower() in {
        s.lower() for s in [*OPTIONS[state['station']], CONFIRM, 'Cancel', 'Check progress']})


def _read(c, state, lock=False):
    from .assistant import open_cases
    from apps.core.models import Case
    if c.persona != 'chidi':
        raise PermissionDenied
    allowed = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    works = FactoryWork.objects.filter(pk=state['work'], case__in=allowed,
                                       case__tenant=c.case.tenant, case__synthetic=c.case.synthetic)
    work = (works.select_for_update() if lock else works).first()
    if not work:
        raise PermissionDenied
    page = invoke(c.actor, APIS[state['station']].read, state['work'])
    page['case_id'] = str(work.case_id)
    if state['station'] == 'Payroll' and page['view'] == 'admitted':
        # The station API looks in the payroll panel, but execution is a work permission.
        from apps.workflows.factory_views import permitted
        page['viewer']['can_prepare'] = not work.cancel_requested and permitted(c.actor, work, 'factory.execute')
    if state['station'] == 'BU' and page['view'] == 'full' and page['saved']['chart']:
        from apps.workflows.finance_station_records import saved
        chart = saved(work, 'chart')
        page['own_chart'] = bool(chart and chart.actor_id == c.actor.pk)
    return page


def current(c, state):
    try:
        if not state:
            return True
        # A thread may contain dozens of past proposals for the same run.
        key = ('finance-station', state['station'], state['work'])
        return cache_read(c, key, lambda: digest(_read(c, state))) == state['pin']
    except (PermissionDenied, Unavailable, ValidationError):
        return False


def needs_worker(*args, **kwargs):
    return False


def _body(spec, value):
    action, *fields = spec
    body = dict(action=action)
    if action in ('decide', 'review_report'):
        body.update(verdict=fields[0], note=value)
    elif action == 'send_back':
        body.update(reason=value)
    elif action == 'hand_on':
        body.update(station=fields[0])
    elif action == 'save':
        key = fields[0]
        if key == 'scope':
            parts = [v.strip() for v in value.split('|')]
            if len(parts) != 4:
                raise ValueError('Use “Request scope change: business_unit | leave | YYYY-MM-DD | name” or choose service_line and restate.')
            values = dict(kind=parts[0], past=parts[1], effective_from=parts[2], name=parts[3])
        elif key == 'chart':
            values = dict(points=[v.strip() for v in value.split('|')])
        elif key == 'other_costs':
            values = dict(pool=value)
        else:
            values = {'timing' if key == 'bu_costs' else 'draft': fields[1]}
        body.update(station=key, values=values)
    if (body.get('verdict') == 'return' or action == 'send_back' or spec[-1] in ('chart', 'other_costs')) and not value:
        raise ValueError('Add a colon and the reason or value after the action. Separate chart points with |.')
    if value and action not in ('decide', 'review_report', 'send_back') and spec[-1] not in ('chart', 'scope', 'other_costs'):
        raise ValueError('Use just the action name, without extra instructions.')
    return body


PARAMETERS = {
    'Return review': 'reason', 'Return report': 'reason', 'Send back': 'what you checked or corrected',
    'Save chart points': 'first point | next point', 'Save cost pool': 'amount',
    'Request scope change': 'business_unit or service_line | leave or restate | YYYY-MM-DD | name',
}


def _values(page, station):
    return (page['saved'].get(station) or {}).get('values', {})


def _reviewed(page):
    saved = page['saved']
    return (_values(page, 'report_review').get('verdict') == 'approve'
            and all(saved[k] and saved[k]['at'] <= saved['report_review']['at'] for k in ('chart', 'ytd')))


def _choices(kind, page):
    """Offer only relevant operations. The native service still authorises every write."""
    stage, viewer = page['stage'], page['viewer']
    publication = page['publish'] or {}
    if page['view'] == 'recipient':
        return ['Acknowledge receipt'] if publication.get('can_receive') else []
    actions = []
    review = viewer['can_review']
    edit = viewer['finance_lead'] or review
    if kind == 'Payroll':
        if viewer['can_prepare']:
            if stage in ('input_review', 'combine', 'combine_review') and not _values(page, 'combine').get('handed_on'):
                actions.append('Hand over combined files')
            if stage in ('match', 'match_review') and not _values(page, 'match').get('handed_on'):
                actions.append('Hand over match')
            if page.get('decision') and page.get('reviewer'):
                actions.append('Remind reviewer')
        if (page['decision'] or {}).get('can_decide'):
            actions.extend(['Approve review', 'Return review'])
        if publication.get('can_publish'):
            actions.append('Publish totals')
        if publication.get('published') and edit:
            if _values(page, 'bu_costs'):
                actions.append('Save cost pool')
            actions.extend(['Use approved totals', 'Wait for publication'])
        return actions
    if stage == 'source_review' and review and page['subjects']:
        actions.append('Approve sources')
    if stage == 'calculate' and viewer['can_prepare']:
        actions.append('Calculate totals')
    if stage in ('result_review', 'historical_review'):
        if page['returned'] and (viewer['can_prepare'] or edit):
            actions.append('Send back')
        elif review and page['subjects']:
            actions.extend(['Approve review', 'Return review'])
    if stage in ('publish', 'disclosure_held'):
        if _reviewed(page) and publication.get('can_publish'):
            actions.append('Publish report')
        if review and not page.get('own_chart') and page['saved']['chart'] and not _values(page, 'chart').get('returned'):
            actions.extend(['Approve report', 'Return report'])
        if edit:
            if page['saved']['ytd']:
                actions.append('Save chart points')
            actions.extend(['Hold comparison', 'Draft straight line'])
    if edit:
        actions.append('Request scope change')
    return actions


def _summary(kind, title, page):
    publication = page['publish'] or {}
    stage = (page['stage'] or ('published' if publication.get('published') else 'awaiting update')).replace('_', ' ')
    lines = [f"{title} · {page['period'] or 'Period pending'} · {stage}"]
    wait = page['waiting']
    if kind == 'Payroll':
        if page['files']:
            files = page['files']
            lines.append(f"{sum(f['status'] == 'complete' for f in files)} of {len(files)} files complete.")
        if page['combined']:
            sheet = page['combined']
            lines.append(f"Combined {sheet['people']} people · {sheet['held']} held.")
        if page['match']:
            match = page['match']
            lines.append(f"HR match · {match['matched']} matched · {match['held']} held.")
        wait = (page['decision'] or {}).get('waiting_for') or wait
        if _values(page, 'bu_costs'):
            lines.append('BU staff costs saved. ' + ('Cost pool saved.' if _values(page, 'other_costs') else 'Cost pool pending.'))
        figures = page['totals'] if page['view'] in ('admitted', 'recipient') else None
    else:
        figures = page['result'] if page['viewer']['can_see_figures'] else None
        sources = page['sources']
        if sources['count']:
            lines.append(f"{sources['reviewed']} of {sources['count']} sources reviewed.")
        if page['returned']:
            lines.append('Returned for changes · ' + page['returned']['note'])
        if page['view'] == 'full' and page['stage'] in ('publish', 'disclosure_held'):
            if not page['saved']['ytd']:
                wait = 'a decision on the year-to-date comparison'
            elif not page['saved']['chart'] or _values(page, 'chart').get('returned'):
                wait = 'updated chart commentary'
                note = _values(page, 'report_review').get('note')
                if note:
                    lines.append('Requested change · ' + note)
            elif not _reviewed(page):
                wait = 'a different reviewer to check the chart and commentary'
            for point in _values(page, 'chart').get('points', []):
                lines.append('• ' + point)
        if _values(page, 'scope'):
            lines.append('Scope change requested. No decision has been recorded.')
    if figures:
        currency = figures.get('currency') or page.get('currency') or ''
        if figures.get('total') is not None:
            lines.append('Eligible total · ' + money(currency, figures['total']))
        for row in figures['units']:
            lines.append(f"{row['unit']} · {money(currency, row['amount'])}")
    if publication.get('received'):
        lines.append('Your receipt is recorded.')
    elif publication.get('published') and publication.get('recipients'):
        people = publication['recipients']
        lines.append(f"{sum(p['received'] for p in people)} of {len(people)} recipients confirmed.")
    if wait:
        lines.append('Waiting for ' + wait + '.')
    return '\n'.join(lines)


def handle(c, question, previous, key, *, hint=None):
    q = question.strip()
    opening = OPEN.fullmatch(q.rstrip('?.'))
    if q.lower().rstrip('?.') == 'cancel':
        return Reply('I discarded the station proposal.')
    state = (dict(station='Payroll' if opening[1].lower() == 'payroll' else 'BU', work=int(opening[2]))
             if opening else {k: previous[k] for k in ('station', 'work')})
    kind = state['station']
    title = f"{kind} · Work #{state['work']}"
    confirming = q.lower() == CONFIRM.lower() and previous.get('body')
    try:
        with transaction.atomic():
            page = _read(c, state, lock=bool(confirming))
            if confirming:
                if digest(page) != previous['pin']:
                    return Reply('The station changed. Reopen it before deciding.')
                if kind == 'Payroll' and previous['body']['action'] == 'receive':
                    if not (page['publish'] or {}).get('can_receive'):
                        raise PermissionDenied
                    invoke(c.actor, payroll_sources.receive_report, page['case_id'], page['publish']['publication_id'],
                           body={'revision': page['case_revision']})
                else:
                    invoke(c.actor, APIS[kind].act, state['work'], body=previous['body'])
                page = _read(c, state)
    except (PermissionDenied, Unavailable, ValidationError) as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else 'I can’t verify this step with your current access.',
                     status='Check required')
    state['pin'] = digest(page)
    summary = _summary(kind, title, page)
    choices = _choices(kind, page)
    label, _, value = q.partition(':')
    choice = next((k for k in OPTIONS[kind] if k.lower() == label.strip().rstrip('?.').lower()), None)
    if choice in choices:
        try:
            body = _body(OPTIONS[kind][choice], value.strip())
        except ValueError as error:
            return Reply(str(error), state=state, title=title)
        state['body'] = dict(body, expected_revision=page['expected_revision'], case_revision=page['case_revision'])
        return Reply(summary + '\n\n' + q + '\nReview the source and this exact action before confirming.',
                     state=state, title=title, status='Review action', suggestions=[CONFIRM, 'Cancel'])
    if confirming:
        summary = 'The station accepted the action.\n' + summary
    elif choice:
        summary += '\nThat action is unavailable for your role at this step.'
    if choices:
        summary += '\n\nAvailable now\n' + '\n'.join(
            '• ' + action + (': ' + PARAMETERS[action] if action in PARAMETERS else '') for action in choices)
    suggestions = [action for action in choices if action not in PARAMETERS][:3]
    return Reply(summary, state=state, title=title, status='Checked', suggestions=[*suggestions, 'Check progress'])
