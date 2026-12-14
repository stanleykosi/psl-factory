"""Read, record or review one scoped Finance service activity using the native fee endpoints."""
import re
from collections import Counter
from decimal import Decimal
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.core.factory_api import finance_reports
from apps.core.presentation import workspace_name
from apps.documents.contracts import digest
from apps.finance import generation, revenue
from apps.finance.report_calculations import TITLES
from apps.finance.report_models import RevenueEntry

from .chat_line_inputs import project
from .chat_line_tools import (
    SKIP, Unavailable, cache_read, cases, command_text, display, invoke, normal, parse_day, say_day,
)
from .chat_types import Reply, link, metric


CAPTURE = 'Record service activity'
REVIEW = 'Review service activity'
SHOW = 'Show service activity'
ACCEPT = 'Accept service fee'
RETURN = 'Return service fee'
HEADINGS = {'capture': CAPTURE, 'review': REVIEW, 'show': SHOW, 'accept': ACCEPT, 'return': RETURN}
LEAD = {'review', 'accept', 'return'}
VERBS = {
    'capture': 'record|capture|log|add|register|enter|create',
    'review': 'review|verify|assess',
    'show': 'show|list|find|open|read|check|see|view',
    'accept': 'accept|approve',
    'return': 'return|reject|send back',
}
TARGET = (r'(?:service delivery|service|delivery|chargeable|billable|revenue) activit(?:y|ies)|'
          r'(?:service|delivery) fees?|(?:billable|chargeable) services?')
REQUEST = re.compile(
    r'^(?:(?:chidi|please|could you|can you|would you|help me|i want to|i need to|let me)\s+)*'
    r'(?P<verb>' + '|'.join(VERBS.values()) + r')\s+'
    r'(?:(?:me|the|an?|new|our|my|this|that|pending|unreviewed|finance)\s+)*(?:' + TARGET + r')\b')


def command(q):
    """Use only an explicit activity request, never a document or model hint."""
    return bool(REQUEST.match(normal(command_text(q))))


def _scope(conversation, lead=False):
    if conversation.persona != 'chidi' or not conversation.actor.is_active:
        raise PermissionDenied
    return revenue.finance_cases(conversation.actor, lead).filter(
        pk__in=cases(conversation).values('pk')).order_by('title', 'pk')


def _gaps(run):
    """Find links that can be resolved here. A classification or duplicate needs a sales correction."""
    rows = [r for r in run.rows.get('sales', ()) if r.get('activity')]
    counts = Counter(row['activity'].upper() for row in rows)
    missing, pending = [], []
    today = timezone.localdate(timezone=revenue.ZONE).isoformat()
    for row in rows:
        ref = row['activity'].upper()
        if counts[ref] != 1 or row['date'] > today:
            continue
        entry = run.activity.get(ref)
        if entry is None:
            missing.append(row)
        elif (entry.day.isoformat() == row['date'] and entry.customer == row['customer']
              and not getattr(entry, 'decision', None)):
            pending.append(entry)
    return missing, pending


def preflight(run, actor):
    if run.kind not in ('accounts', 'units') or not run.missing.get('sales'):
        return '', ''
    missing, pending = _gaps(run)
    if pending:
        item = pending[0]
        lead = revenue.finance_cases(actor, True).filter(pk=item.case_id).exists()
        if item.rate is None:
            text = 'The price is missing. A Finance Lead can return it for pricing.'
        elif lead:
            text = 'You can check the quantity, rate and evidence here before accepting or returning the fee.'
        else:
            text = 'A Finance Lead needs to check the fee. You can inspect the record here.'
        return f'{item.reference} · {item.service} for {item.customer}. {text}', REVIEW if lead else SHOW
    if missing:
        row = missing[0]
        return (f"Sales row {row['reference']} points to {row['activity']}. If this service was delivered, "
                "you can record its quantity and pricing evidence here for Finance review."), CAPTURE
    return '', ''


# Keep these aliases local. "Service", "reference" and "evidence" have different
# meanings in PMO and billing. None of the values comes from an LLM argument.
FIELDS = {
    'project': ('project', 'workspace'),
    'day': ('day', 'date', 'activity date', 'delivery date', 'service date'),
    'unit': ('unit', 'team', 'business unit', 'service team'),
    'service': ('service', 'service type'),
    'reference': ('reference', 'ref', 'source reference', 'activity reference'),
    'customer': ('customer', 'client'),
    'quantity': ('quantity', 'count', 'billable quantity', 'units'),
    'rate': ('rate', 'unit rate', 'unit price', 'price'),
    'evidence': ('evidence', 'proof', 'pricing evidence'),
    'reason': ('reason', 'note', 'review note'),
}
NAMES = {label: key for key, labels in FIELDS.items() for label in labels}
LABEL = '|'.join(sorted(NAMES, key=len, reverse=True))
LABELED = re.compile(r'(?:^|[\n;,]\s*)(' + LABEL + r')\s*(?::|=|\bis\b)\s*', re.I)
EDIT = re.compile(r'^(?:please )?(?:change|edit|set|correct|replace|update) (?:the )?(' + LABEL +
                  r')(?: (?:to|with) (.+))?$', re.I | re.S)
BECAUSE = re.compile(r'\s+(?:because|with reason|reason[:=])\s*(.+)$', re.I | re.S)


def _fields(f):
    # Flow has already parsed its shared labels. Use only the activity contract.
    for name in list(f.raw):
        if name not in FIELDS:
            f.raw.pop(name)
    found = list(LABELED.finditer(f.text))
    updates = {}
    for i, item in enumerate(found):
        stop = found[i + 1].start() if i + 1 < len(found) else len(f.text)
        field = NAMES[item[1].lower()]
        if field in updates:
            raise Unavailable('I found two values for the same field. Give me one value per field to check.')
        updates[field] = f.text[item.end():stop].strip()
    change = EDIT.fullmatch(f.text) if f.waiting else None
    if change:
        updates[NAMES[change[1].lower()]] = (change[2] or '').strip()
    for field, value in updates.items():
        f.clear(field)
        f.raw[field] = value
        f.edited = True
    if 'project' in updates and f.state.get('case_id'):
        raise Unavailable('Open a new activity request to use a different workspace.')


def _action(text):
    found = REQUEST.match(normal(command_text(text)))
    if not found:
        return ''
    return next(k for k, verbs in VERBS.items() if re.fullmatch(verbs, found['verb']))


def _tail(f, action):
    found = re.search(r'\b(?:' + TARGET + r')\b(.*)$', command_text(f.text), re.I)
    value = found[1].strip(' ,:') if found else ''
    if action == 'capture':
        delivery = re.fullmatch(r'for (.+?) on (.+)', value, re.I)
        if delivery:
            f.raw.setdefault('customer', delivery[1].strip())
            f.raw.setdefault('day', delivery[2].strip())
            return
    reason = BECAUSE.search(' ' + value)
    if reason and action in ('accept', 'return'):
        f.raw.setdefault('reason', reason[1].strip())
        value = (' ' + value)[:reason.start()].strip()
    if not value or normal(value) in ('please', 'for review', 'for this report', 'for the report'):
        return
    if action in ('show', 'review') and re.match(r'^(?:for|in|from)\s', value, re.I):
        from .chat_report_intents import dates
        try:
            periods = dates(value.casefold(), timezone.localdate(timezone=revenue.ZONE), 'accounts')
        except ValueError:
            periods = []
        if len(periods) == 1 and not periods[0][1]:
            f.state['month'] = periods[0][0]
            return
    ref = re.sub(r'^(?:(?:for|with)\s+)?(?:(?:source )?(?:reference|ref)(?:\s+|\s*[:=#]\s*))?', '', value, flags=re.I)
    if ref:
        f.raw.setdefault('reference', ref.strip(' "“”'))


def plan(f, previous):
    action = _action(f.text)
    if not action or f.conversation.persona != 'chidi':
        raise PermissionDenied
    f.state.update(action=action, line='')
    _tail(f, action)
    prior = previous.get('flow') == 'service_activity'
    report = previous.get('service_report')
    if not f.raw.get('project'):
        if report:
            f.state.update(service_report=report, case_id=report['case_id'])
        elif prior and previous.get('case_id'):
            f.state['case_id'] = previous['case_id']
            if previous.get('report_context'):
                f.state['report_context'] = previous['report_context']
        if (prior and previous.get('entry') and action != 'capture' and not f.raw.get('reference')
                and not f.state.get('month') and not re.search(r'\b(?:pending|activities|fees)\b', normal(f.text))):
            f.state['entry'] = previous['entry']
    if re.search(r'\b(?:pending|unreviewed)\b', normal(command_text(f.text))):
        f.state['pending'] = True


def _record(entry):
    return revenue.fields(entry, None, False)


def _pin(entry):
    return [entry.pk, digest(_record(entry))]


def _entries(case):
    return RevenueEntry.objects.filter(case=case).select_related('decision').order_by('-day', '-pk')


def _report(case, actor, context):
    if context.get('case_id') != str(case.pk) or context.get('kind') not in ('accounts', 'units'):
        raise PermissionDenied
    run = generation.Run(case, context['period'], context['kind'], actor)
    if run.pin != context.get('input_pin'):
        raise Unavailable('The report inputs changed. Check the latest report before continuing.')
    return run


def current(conversation, state):
    """Recheck the project, lead role, selected entry and any originating report on every read."""
    action = state.get('action')
    if action not in HEADINGS or conversation.persona != 'chidi':
        return False
    cid = state.get('case_id')
    keys = [cid] if cid else state.get('option_cases', [])
    if not keys or state.get('attachments'):
        return False
    lead = action in LEAD
    projects = cache_read(conversation, ('service_scope', lead, tuple(keys)),
                          lambda: list(_scope(conversation, lead).filter(pk__in=keys)))
    if len(projects) != len(keys):
        return False
    if not cid:
        return state.get('asking') == 'project'
    case = projects[0]
    if state.get('workspace') != workspace_name(case):
        return False
    report = state.get('service_report')
    if report:
        try:
            cache_read(conversation, ('service_report', digest(report)), lambda: _report(case, conversation.actor, report).pin)
        except Unavailable:
            return False
    if state.get('report_context') and state['report_context'].get('case_id') != cid:
        return False
    if state.get('missing_reference'):
        ref = state['missing_reference']
        if cache_read(conversation, ('service_missing', cid, ref), lambda: _entries(case).filter(reference=ref).exists()):
            return False
    pins = [state['entry']] if state.get('entry') else state.get('entry_options', [])
    if pins:
        ids = [item[0] for item in pins]
        live = cache_read(conversation, ('service_entries', cid, tuple(ids)),
                          lambda: sorted(_pin(row) for row in _entries(case).filter(pk__in=ids)))
        if live != sorted(pins):
            return False
    return True


def _actual_day(value):
    day = parse_day(value)
    if day > timezone.localdate(timezone=revenue.ZONE):
        raise ValueError
    return day.isoformat()


def _plain(value):
    if (normal(value) in SKIP | {'confirm', 'yes', 'go ahead', 'ok', 'do it', 'n a'}
            or not value.strip() or any(ord(ch) < 32 for ch in value)):
        raise ValueError
    return value.strip()


def _reference(value):
    ref = _plain(value).upper()
    if len(ref) > 100:
        raise ValueError
    return ref


def _numeric(value, *, rate=False):
    text = value.strip()
    if rate:
        if normal(text) in SKIP | {'unpriced', 'unknown price', 'price unknown', 'not priced'}:
            return None
        text = re.sub(r'^(?:₦|NGN)\s*', '', text, flags=re.I)
    if re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?', text):
        text = text.replace(',', '')
    digits = 6 if rate else 4
    if not re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,' + str(digits) + r'})?', text):
        raise ValueError
    if not rate and Decimal(text) <= 0:
        raise ValueError
    return text


def _money(value):
    return 'Unknown' if value is None else f'₦{Decimal(value):,.2f}'


def _number(value):
    if value is None:
        return 'Unknown'
    integer, _, fraction = value.partition('.')
    return (integer + '.' + fraction.rstrip('0')).rstrip('.')


def _report_link(context):
    return link('Check report inputs', '/finance/reports?' + urlencode(
        dict(case=context['case_id'], period=context['period'], generate=context['kind'])))


def _bind_sales(f, run):
    missing, pending = _gaps(run)
    if f.state['action'] != 'capture':
        if pending and not f.state.get('entry') and not f.raw.get('reference'):
            f.state['report_targets'] = [item.pk for item in pending]
        return
    if not missing:
        return
    # An attested sales row may identify a missing delivery. It cannot supply a
    # price, count, service classification or the human decision to record it.
    raw = f.raw.get('reference', '').upper()
    if raw and not any(item['activity'].upper() == raw for item in missing):
        raise Unavailable('That reference does not match a missing service on this report. Check the sales row.')
    if raw:
        f.raw['sale_link'] = raw
    choices = [(item['activity'].upper(),
                f"{item['activity']} · {item['customer']} · {item['date']} · sales row {item['reference']}")
               for item in missing]
    ref = f.choose('sale_link', 'Sales record', choices, prompt='Which missing delivery should I check?')
    item = next(row for row in missing if row['activity'].upper() == ref)
    for key, value in [('reference', ref), ('customer', item['customer']), ('day', item['date'])]:
        supplied = f.raw.get(key, f.values.get(key))
        if supplied and (supplied.upper() if key == 'reference' else supplied) != value:
            raise Unavailable('The reference, customer or delivery date differs from the sales row. '
                              'Check that source before recording this fee.')
        f.raw.pop(key, None)
        f.values[key] = value
    f.state['sale'] = f"{ref} · {item['customer']} · {item['date']}"


def _capture(f):
    anchor = f.state.get('sale', '')
    intro = f'Sales expects {anchor}. ' if anchor else ''
    team = f.choose('unit', 'Delivery team', [(team, team) for team in revenue.DRIVERS],
                    prompt=intro + 'Which team delivered the service?')
    service = f.choose('service', 'Service', [(s, s) for s in revenue.DRIVERS[team]],
                       prompt=f'Which {team} service did the customer receive?')
    day = f.field('day', 'Delivered on', 'When was it delivered? Use an actual date such as 3 January 2026.',
                  parse=_actual_day, max_len=40)
    customer = f.field('customer', 'Customer', 'Which customer received the service?', parse=_plain, max_len=120)
    reference = f.field('reference', 'Source reference', 'What unique reference identifies this delivery?',
                        parse=_reference, max_len=100)
    existing = _entries(f.case).filter(reference=reference).first()
    if existing:
        return _receipt(f, existing, 'Already recorded',
                        'This reference is already in Finance. I have not recorded it again.')
    f.state['missing_reference'] = reference
    quantity = f.field('quantity', 'Billable quantity',
                       f'How many units of {service} did {customer} receive? Use a positive quantity with up to four decimal places.',
                       parse=_numeric, max_len=32)
    rate = f.field('rate', 'Unit price (NGN)',
                   'What was the agreed price per unit in naira? Give up to six decimal places. '
                   'Say “unknown” if the price is missing. Enter 0 only for a confirmed zero rate.',
                   parse=lambda v: _numeric(v, rate=True), max_len=40, suggestions=['Unknown'])
    evidence = f.field('evidence', 'Evidence',
                       'Which service record or pricing document supports the quantity and price? '
                       'Give a reference or a short explanation of what is missing.',
                       parse=_plain, max_len=400)
    body = dict(unit=team, service=service, day=day, customer=customer, reference=reference,
                quantity=quantity, rate=rate, evidence=evidence)
    projected = revenue.amount(RevenueEntry(quantity=Decimal(quantity),
                                            rate=Decimal(rate) if rate is not None else None))
    f.facts.append(('Calculated fee', _money(projected)))
    effect = ('I’ll record an unpriced delivery. Finance must return it for pricing before a corrected fee can be accepted.'
              if rate is None else 'I’ll record the delivery for a Finance Lead to review. This does not book a sale or issue an invoice.')
    f.confirm('Confirm service activity', [body, f.state.get('service_report')], effect)
    saved = invoke(f.actor, finance_reports.capture, str(f.case.pk), body=body)
    row = _entries(f.case).get(pk=saved['id'])
    return _receipt(f, row, 'Awaiting pricing' if row.rate is None else 'Awaiting Finance review',
                    'I recorded the delivery in Finance.')


def _receipt(f, row, status, message):
    state = dict(flow='service_activity', action=f.state['action'], case_id=str(f.case.pk),
                 workspace=workspace_name(f.case), entry=_pin(row))
    info = _record(row)
    amount = _money(info['amount'])
    context = f.state.get('report_context')
    day = say_day(row.day)
    suggestions = []
    links = [link('Open Finance activity', '/finance/reports?' + urlencode(
        dict(case=f.case.pk, period=row.day.strftime('%Y-%m'), activity='1')) + '#activity')]
    if context:
        state['report_context'] = context
        suggestions.append('Check report inputs again')
        links.insert(0, _report_link(context))
    facts = [message, f"{row.reference} · {row.customer} · {day} · {state['workspace']}",
             f"{row.unit} · {row.service} · {_number(info['quantity'])} units · {amount}"]
    if info['state'] == 'accepted':
        facts.append(f'Finance accepted the fee. Link {row.reference} on the sales row for {row.customer} dated '
                     f'{row.day.isoformat()}. Leave quantity and price blank there. Finance still confirms when the '
                     'sale was earned and which reporting unit receives it.')
    elif info['state'] == 'returned':
        facts.append('Finance returned this fee. Keep the original, record corrected evidence under a new reference '
                     'and replace the sales extract if it still points to this record.')
    else:
        if row.rate is None:
            facts.append('The fee remains unknown. A Finance Lead can return it for pricing.')
        else:
            facts.append('A Finance Lead still needs to check the amount and evidence.')
        if revenue.finance_cases(f.actor, True).filter(pk=f.case.pk).exists():
            suggestions.insert(0, REVIEW)
    if info['reason']:
        facts.append('Review note · ' + display(info['reason']))
    if context:
        facts.append(f"Recheck {TITLES[context['kind']].lower()} for {context['period']} to see what remains.")
    return Reply('\n\n'.join(facts), state=state, title=f"{row.service} · {row.reference}", status=status,
                 links=links, metrics=[metric('Service fee', amount, info['state'].capitalize())],
                 suggestions=[*suggestions, 'Show pending service activities', CAPTURE][:4],
                 sources=[dict(label='Finance service activity', url=links[-1]['url'],
                               record={'field': 'finance_service_activity', 'pk': row.pk})])


def _choose_entry(f):
    selected = f.state.get('entry')
    ref = f.raw.pop('reference', '').strip().upper()
    entries = _entries(f.case)
    if selected:
        item = entries.filter(pk=selected[0]).first()
        if not item or _pin(item) != selected or (ref and item.reference != ref):
            raise Unavailable('The selected activity or its review changed. Open the current record first.')
        return item
    if f.state.get('month'):
        entries = revenue.period_entries(f.case, f.state['month'])
    if ref:
        entries = entries.filter(reference=ref)
    elif f.state.get('report_targets'):
        entries = entries.filter(pk__in=f.state['report_targets'])
    elif f.state.get('pending') or f.state['action'] in LEAD:
        entries = entries.filter(decision__isnull=True)
    items = list(entries[:121])
    if not items:
        text = ('I couldn’t find that exact reference in this workspace. Check its spelling and punctuation.'
                if ref else 'I found no matching service activity here for this request.')
        return Reply(text, title=f.title, status='No match', suggestions=[CAPTURE, 'Show pending service activities'])
    f.state['entry_options'] = [_pin(row) for row in items[:120]]
    rows = [(row.pk, f"{row.reference} · {row.customer} · {say_day(row.day)} · {row.service} · {_money(revenue.amount(row))}",
             row.reference) for row in items[:120]]
    prompt = 'Which service activity should I open? You can give its exact reference or choose a number.'
    if len(items) > 120:
        prompt += ' I’m showing the latest 120. To look further back, ask for an exact reference.'
    pk = f.choose('activity_id', 'Activity', rows, prompt=prompt, auto=bool(ref or f.state.get('report_targets')))
    # The review below presents and pins the same complete entry on every turn.
    # A transient picker label would make a direct proposal differ on confirmation.
    f.facts.pop()
    item = next(row for row in items if row.pk == pk)
    f.state.pop('entry_options', None)
    f.state.pop('report_targets', None)
    f.state['entry'] = _pin(item)
    return item


def _review(f):
    item = _choose_entry(f)
    if isinstance(item, Reply):
        return item
    data = _record(item)
    amount = _money(data['amount'])
    price = 'Unknown' if data['rate'] is None else '₦' + _number(data['rate'])
    evidence = display(item.evidence)
    description = (f"{item.reference} · {item.customer} · {say_day(item.day)}\n"
                   f"{item.unit} · {item.service} · {_number(data['quantity'])} units at {price} each. "
                   f"Fee · {amount}\nEvidence · {evidence}")
    action = f.state['action']
    if data['state'] != 'pending' or action == 'show':
        return _receipt(f, item, data['state'].capitalize(), f'Unit price · {price}\nEvidence · {evidence}')
    if f.waiting == 'decision':
        choice = normal(BECAUSE.split(command_text(f.text))[0])
        if choice in ('accept', 'accept the fee', normal(ACCEPT), 'return', 'return the fee', normal(RETURN)):
            action = 'accept' if choice.startswith('accept') else 'return'
            f.state['action'] = action
            match = BECAUSE.search(command_text(f.text))
            if match:
                f.raw['reason'] = match[1].strip()
    if action == 'review' or (item.rate is None and action == 'accept'):
        if action == 'accept':
            f.clear('reason')
        f.state['action'] = 'review'
        priced = item.rate is not None
        question = ('Accept this calculation or return it with a reason?' if priced
                    else 'The price is missing. Finance can only return this activity for pricing.')
        f.ask('decision', description + '\n\n' + question,
              suggestions=[ACCEPT, RETURN, 'Cancel'] if priced else [RETURN, 'Cancel'])
    accept = action == 'accept'
    f.facts.extend([('Activity', f'{item.reference} · {item.customer} · {say_day(item.day)}'),
                    ('Service', f'{item.unit} · {item.service}'), ('Quantity', _number(data['quantity'])),
                    ('Unit price', price), ('Calculated fee', amount), ('Evidence', evidence)])
    reason = f.field('reason', 'Review reason', description + '\n\nWhat reason should I record for ' +
                     ('accepting' if accept else 'returning') + ' this fee?', parse=_plain, max_len=800)
    phrase = 'Confirm fee acceptance' if accept else 'Confirm fee return'
    effect = ('I’ll accept this fee for use in a matching sales row. This does not approve a report or issue an invoice.'
              if accept else 'I’ll return this fee. The original stays on file and a correction needs a new source reference.')
    body = dict(accept=accept, reason=reason)
    f.confirm(phrase, [f.state['entry'], body, f.state.get('service_report')], effect)
    invoke(f.actor, finance_reports.decide, str(f.case.pk), item.pk, body=body)
    reviewed = _entries(f.case).get(pk=item.pk)
    return _receipt(f, reviewed, 'Fee accepted' if accept else 'Fee returned', 'I recorded your Finance review.')


@transaction.atomic
def apply(f):
    action = f.state.get('action')
    if action not in HEADINGS or f.state.get('attachments') or f.conversation.persona != 'chidi':
        raise PermissionDenied
    _fields(f)
    f.title = HEADINGS[action]
    project(f, None, rows=_scope(f.conversation, action in LEAD))
    if f.waiting == 'confirm':
        # Serialize the final source recheck with Finance uploads and all native
        # activity mutations. The typed endpoint also checks the current role.
        if not revenue.finance_cases(f.actor, action in LEAD).select_for_update().filter(pk=f.case.pk).first():
            raise PermissionDenied
    f.state['workspace'] = workspace_name(f.case)
    context = f.state.get('service_report')
    if context:
        run = _report(f.case, f.actor, context)
        f.state['report_context'] = {key: context[key] for key in ('kind', 'period', 'case_id', 'cutoff') if context.get(key)}
        _bind_sales(f, run)
    if action == 'capture':
        return _capture(f)
    return _review(f)
