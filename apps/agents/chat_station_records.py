"""Human station checks on the same register, inventory and forecast shown on the work page."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.core.factory_api import finance_stations as api
from apps.core.models import Case
from apps.core.read_budget import ReadLimit
from apps.documents.contracts import digest
from apps.workflows import finance_line_records as records
from apps.workflows.models import FactoryWork
from .chat_line_tools import Unavailable, cache_read, invoke
from .chat_types import Reply, money

OPEN = re.compile(r'(?:please )?(?:show |open |check )?(fixed[ -]assets?|ppe|schedules?|(?:cash )?forecast) '
                  r'stations? (?:for )?(?:work )?#?([1-9]\d{0,15})', re.I)
READ = {
    records.PPE: ('Fixed assets', api.ppe_read),
    records.SCHEDULES: ('Schedules', api.schedules_read),
    records.FORECAST: ('Cash forecast', api.forecast_read),
}
CHECKS = {
    'register': 'Record register check', 'inputs': 'Record forecast inputs', 'opening': 'Record opening cash',
    'inventory': 'Record inventory', 'requests': 'Record requests', 'reminder': 'Record reminder',
}
HINTS = {
    'inventory': 'Use monthly = separate or monthly = existing_output. Add schedule key = owner name or #ID. '
                 'Separate entries with |. Say “keep current” to keep the current choices.',
    'requests': 'Use schedule key = request wording. Separate multiple requests with |. This replaces the current list.',
    'reminder': 'Give the requested schedule keys, separated by |.',
}
CONFIRM = 'Confirm station record'
PROGRESS = 'Check progress'
CANCEL = {'cancel', 'never mind'}
ERRORS = (PermissionDenied, ValidationError, ReadLimit, Http404, Unavailable)


def _choice(text):
    label = text.partition(':')[0].strip().casefold()
    return next((k for k, phrase in CHECKS.items() if phrase.casefold() == label), None)


def matches(question, state):
    q = question.strip().rstrip('?.')
    if OPEN.fullmatch(q):
        return True
    return bool(state.get('line') in READ and (
        _choice(q) or q.casefold() in CANCEL | {CONFIRM.casefold(), PROGRESS.casefold()}
        or state.get('asking') and not question.strip().endswith('?')))


def needs_worker(*args, **kwargs):
    return False


def _read(c, state, lock=False):
    from .assistant import open_cases
    if c.persona != 'chidi' or not c.actor.is_active:
        raise PermissionDenied
    allowed = open_cases(c.actor, 'chidi') if c.scope == 'department' else Case.objects.filter(pk=c.case_id)
    rows = FactoryWork.objects.filter(case__in=allowed, case__tenant=c.case.tenant, case__synthetic=c.case.synthetic,
                                      definition=state['line'], pk=state['work'])
    work = (rows.select_for_update() if lock else rows).first()
    if not work:
        raise PermissionDenied
    page = invoke(c.actor, READ[state['line']][1], work.pk)
    page['source_head'] = work.source_head_id
    if work.cancel_requested or work.status in ('cancelled', 'followup_needed'):
        page['can_record'] = False
    return page


def current(c, state):
    if not state:
        return True
    try:
        key = ('finance-record', state['line'], state['work'])
        return cache_read(c, key, lambda: digest(_read(c, state))) == state['pin']
    except ERRORS:
        return False


def _options(line, page):
    if not page['can_record']:
        return []
    if line == records.PPE:
        return ['register'] if page['register'] and not page['sent'] else []
    if line == records.FORECAST:
        if not page['inputs'] or page['opening_saved']:
            return []
        return ['opening' if page['inputs_saved'] else 'inputs']
    if page['kind'] != 'inventory' or not page['schedules']:
        return []
    actions = []
    if page['requests']:
        actions.append('reminder')
    if page['inventory'] and any(row['owner_id'] for row in page['schedules']):
        actions.append('requests')
    return actions + ['inventory']


def _summary(line, page):
    header = page['header']
    lines = [' · '.join(filter(None, [header['entity'], header['period'], page['stage'].replace('_', ' ')]))]
    if line == records.PPE and page['register']:
        reg = page['register']
        ties = {True: 'ties to control', False: 'differs from control', None: 'control unresolved'}[reg['ties']]
        lines.extend([f"{reg['assets']} assets · {reg['added']['count']} additions · {reg['disposed']['count']} disposals",
                      f"Closing cost · {money(reg['currency'], reg['closing_cost'])} · {ties}",
                      f"Missing dates · {len(reg['undated'])}"])
        if page['sent']:
            lines.append('Register checked by ' + page['sent']['by'] + '. This is separate from review.')
    elif line == records.FORECAST and page['inputs']:
        data = page['inputs']
        for key, label in [('money_in_known', 'Known inflows'), ('money_out_known', 'Known outflows'),
                           ('opening_total', 'Opening cash')]:
            lines.append(label + ' · ' + money(data['currency'], data[key]))
        unknown = sum(data[k]['unknown'] for k in ('receivable', 'other_inflow', 'outflow'))
        lines.append(f"Unknown amounts · {unknown} · coverage omissions · {len(data['omissions'])}")
        for station in ('inputs', 'opening'):
            if saved := page[station + '_saved']:
                lines.append(f"{station.capitalize()} checked by {saved['by']}.")
    elif line == records.SCHEDULES:
        if page['kind'] != 'inventory':
            lines.append('This is an income schedule. Owner requests belong to the schedule inventory.')
        else:
            monthly = page['monthly_performance']
            lines.append('Monthly performance · ' + (monthly['recorded'] or monthly['policy']).replace('_', ' '))
            for row in page['schedules']:
                status = 'reminded' if row['reminded'] else 'requested' if row['request'] else 'not requested'
                gaps = ', '.join(row['needs']) if row['needs'] else 'no listed gaps'
                lines.append(f"• {row['key']} · {row['owner'] or 'owner missing'} · {status} · {gaps}")
        if page['review_hold']:
            lines.append(page['review_hold'])
    else:
        lines.append('The current source is unavailable for this check.')
    return '\n'.join(lines)


def _pairs(text):
    values = {}
    for part in text.split('|'):
        key, _, value = part.partition('=')
        key, value = key.strip(), value.strip()
        if not key or not value or key in values:
            raise ValueError('Use each key once with a nonempty value.')
        values[key] = value
    return values


def _schedule_payload(c, page, station, text):
    rows = {r['key']: r for r in page['schedules']}
    if station == 'reminder':
        keys = list(dict.fromkeys(k.strip() for k in text.split('|')))
        if not all(k in rows and rows[k]['request'] for k in keys):
            raise ValueError('Choose only schedules with a recorded request.')
        return {'schedules': keys}, ', '.join(keys)
    if station == 'requests':
        items, summary = [], []
        for key, value in _pairs(text).items():
            if key not in rows or not rows[key]['owner_id'] or len(value) > records.REQUEST_LIMIT:
                raise ValueError('Each request needs a current schedule, an assigned owner and up to 1,000 characters.')
            items.append(dict(schedule=key, text=value))
            summary.append(f"{key} · {rows[key]['owner']} · {value}")
        return {'requests': items}, '\n'.join(summary)
    fields = {} if text.casefold() == 'keep current' else _pairs(text)
    monthly = fields.pop('monthly', page['monthly_performance']['recorded'])
    if monthly is not None and monthly not in records.MONTHLY:
        raise ValueError('Choose separate or existing_output for monthly performance.')
    owners = {key: row['owner_id'] for key, row in rows.items() if row['owner_id']}
    for key, value in fields.items():
        if key not in rows:
            raise ValueError('Use a schedule key shown in the inventory.')
        owner = f'#{c.actor.pk}' if value.casefold() == 'me' else value.casefold()
        hits = [p for p in page['people'] if owner in (p['name'].casefold(), f"#{p['id']}")]
        if len(hits) != 1:
            raise ValueError('Choose one active project owner by exact name or #ID.')
        owners[key] = hits[0]['id']
    names = {p['id']: p['name'] for p in page['people']}
    summary = ['Monthly performance · ' + (monthly or 'undecided')]
    for key, pk in owners.items():
        summary.append(f"{key} · {names.get(pk, rows[key]['owner'])} (#{pk})")
    return dict(owners=owners, monthly_performance=monthly), '\n'.join(summary)


def handle(c, question, previous, key, *, hint=None):
    text = question.strip()
    q = text.casefold().rstrip('?.')
    if q in CANCEL:
        return Reply('I discarded this check.', status='Cancelled')
    opening = OPEN.fullmatch(q)
    if opening:
        line = records.SCHEDULES if q.find('schedule') >= 0 else records.FORECAST if 'forecast' in q else records.PPE
        state = dict(line=line, work=int(opening[2]))
    else:
        state = {k: previous[k] for k in ('line', 'work')}
        line = state['line']
    title = f"{READ[line][0]} · Work #{state['work']}"
    confirm = not opening and q == CONFIRM.casefold() and previous.get('body')
    try:
        with transaction.atomic():
            page = _read(c, state, lock=bool(confirm))
            if confirm:
                if digest(page) != previous['pin'] or previous['body']['station'] not in _options(line, page):
                    return Reply('This station changed. Check the latest work before recording your decision.',
                                 status='Check required', suggestions=[title.split(' · ')[0] + f" stations for work #{state['work']}"])
                invoke(c.actor, api.station_record, state['work'], body=previous['body'])
                page = _read(c, state)
    except ERRORS as exc:
        return Reply(exc.message if isinstance(exc, Unavailable) else 'I can’t verify this station with your current access.',
                     status='Check required')
    state['pin'] = digest(page)
    summary = _summary(line, page)
    choices = _options(line, page)
    if confirm:
        summary = CHECKS[previous['body']['station']] + ' · recorded.\n' + summary
    elif not opening and q != PROGRESS.casefold():
        choice = _choice(text)
        value = text.partition(':')[2].strip() if choice else text
        station = choice or previous.get('asking')
        if station in choices:
            body = dict(station=station, expected_revision=page['expected_revision'], case_revision=page['case_revision'])
            if station in HINTS:
                try:
                    if not value:
                        raise ValueError('')
                    body['payload'], detail = _schedule_payload(c, page, station, value)
                except ValueError as exc:
                    state['asking'] = station
                    lines = [summary, str(exc), HINTS[station]]
                    if station == 'inventory':
                        lines.append('Owners · ' + ', '.join(f"{p['name']} #{p['id']}" for p in page['people']))
                    return Reply('\n'.join(filter(None, lines)), title=title, state=state, status='Your input', suggestions=['Cancel'])
            else:
                if len(value) > 2000:
                    return Reply('Keep the note under 2,000 characters.', title=title, state=state, status='Your input')
                body['note'] = detail = value
                if line == records.FORECAST:
                    body['payload'] = {'changes': []}      # checked as the source gives it; changes are made on the page
            state['body'] = body
            effect = 'This records your check. It does not approve the work or send an external message.'
            if station in ('requests', 'reminder'):
                effect = 'This records the listed items as the current set. No external message will be sent.'
            return Reply('\n'.join(filter(None, [summary, CHECKS[station], detail, effect])), state=state, title=title,
                         status='Review action', suggestions=[CONFIRM, 'Cancel'])
        summary += '\nThat check is unavailable at this step with your current access.'
    return Reply(summary, state=state, title=title, status='Recorded' if confirm else 'Checked',
                 suggestions=[*(CHECKS[k] for k in choices), PROGRESS])
