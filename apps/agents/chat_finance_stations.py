"""Private, revision-bound forms for business-unit and payroll runs."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import bu_stations, payroll_stations
from apps.documents.contracts import digest
from apps.workflows.models import FactoryWork
from .chat_line_tools import invoke, Unavailable
from .chat_types import Reply

OPEN = re.compile(r'(?:please )?(?:show |open |check )?(payroll|bu|business[ -]unit) stations? (?:for )?(?:work )?#?([1-9]\d{0,15})', re.I)
CONFIRM = 'Confirm station action'
APIS = {'Payroll': payroll_stations, 'BU': bu_stations}
OPTIONS = {
    'Payroll': {'Hand over combined files': ('hand_on', 'combine'), 'Hand over match': ('hand_on', 'match'),
                'Remind reviewer': ('remind',), 'Publish totals': ('publish',),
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
    if not (works.select_for_update() if lock else works).first():
        raise PermissionDenied
    return invoke(c.actor, APIS[state['station']].read, state['work'])


def current(c, state):
    try:
        return not state or digest(_read(c, state)) == state['pin']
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
                invoke(c.actor, APIS[kind].act, state['work'], body=previous['body'])
                page = _read(c, state)
    except (PermissionDenied, Unavailable, ValidationError) as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else 'I can’t verify this step with your current access.',
                     status='Check required')
    state['pin'] = digest(page)
    stage = (page.get('stage') or 'awaiting update').replace('_', ' ')
    summary = f"{title} · {page.get('period') or 'Period pending'} · {stage}"
    if page.get('waiting'):
        summary += '\n' + str(page['waiting'])
    label, _, value = q.partition(':')
    label = label.rstrip('?.')
    options = OPTIONS[kind]
    choice = next((k for k in options if k.lower() == label.lower().strip()), None)
    if choice:
        try:
            body = _body(options[choice], value.strip())
        except ValueError as error:
            return Reply(str(error), state=state, title=title)
        state['body'] = dict(body, expected_revision=page['expected_revision'], case_revision=page['case_revision'])
        return Reply(summary + '\n\n' + q + '\nReview the source and this exact action before confirming.',
                     state=state, title=title, status='Review action', suggestions=[CONFIRM, 'Cancel'])
    if confirming:
        summary = 'The station accepted the action.\n' + summary
    summary += '\n\nStation actions depend on your role and the current step.\n' + ' · '.join(options)
    return Reply(summary, state=state, title=title, status='Checked', suggestions=['Check progress'])
