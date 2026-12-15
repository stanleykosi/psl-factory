"""Read unpaid PSL invoices through the Finance payments service, without inferring receipts or due dates."""
import re

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import payments_overview as payments
from .chat_types import Reply, link, metric, money


MORE = {'next', 'show more', 'next page', 'next balances', 'more balances'}
PAGE = 6


def request(q, previous):
    if previous.get('mode') == 'balances' and q in MORE:
        return True
    return bool(re.fullmatch(
        r'(?:(?:chidi|please|could you|can you|would you|have we got|do we have|are there|are|'
        r'show me|show|list|check|give me|which|what|how many|any|all|our|my|the|of|psl) ){0,12}'
        r'(?:(?:unpaid|outstanding|overdue|part paid|past due) (?:customer )?invoices?'
        r'|invoices? (?:are |is |still )*(?:unpaid|outstanding|overdue|part paid|past due|left to collect))'
        r'(?: today| right now| please)?', q))


def _read(conversation, scope, before):
    actor = conversation.actor
    if conversation.persona != 'chidi':
        raise PermissionDenied
    now = timezone.localdate()
    cache = getattr(conversation, '_chat_read_cache', {})
    key = ('balances', conversation.pk, before, now)
    if key in cache:
        return cache[key]
    allowed = scope.filter(pk__in=granted(actor, ['finance.read']))
    if not allowed.exists():
        raise PermissionDenied
    rows, _, cursor, partial = payments.page(actor, allowed, '', '', before, now)
    items = []
    for row in rows:
        if row['key'] in ('paid', 'voided'):
            continue
        who = row['customer'] or row['workspace']
        known = row['owed'] is not None and row['key'] != 'unknown'
        age = row['age_days'] if known else None
        if known:
            amount = f"{money(row['currency'], row['owed'])} outstanding"
            if row['paid'] is not None and row['paid'] > 0:
                amount += f" · {money(row['currency'], row['paid'])} paid"
            timing = ('Age not verified' if age is None else
                      f"{age} day{'s' if age != 1 else ''} overdue" if age else 'Not overdue')
        else:
            amount = 'Balance unknown'
            timing = row.get('reason') or 'Recheck payments and corrections'
        text = f"{who} · {row['reference']}\n{amount} · {timing}"
        items.append((text, row['records'], known, age, row['key']))
    pin = digest([conversation.actor_id, str(conversation.pk), str(now), before, len(rows), items, cursor, partial])
    cache[key] = (pin, now, items, cursor, partial)
    return cache[key]


def current(conversation, scope, state):
    try:
        return state['pin'] == _read(conversation, scope, state['before'])[0]
    except PermissionDenied:
        return False


def reply(conversation, scope, q, previous):
    before, offset = None, 0
    focus = 'late' if re.search('overdue|past due', q) else 'part' if 'part paid' in q else 'all'
    if previous.get('mode') == 'balances' and q in MORE:
        if not current(conversation, scope, previous):
            return Reply('The payment records changed. Ask for the latest balances to restart the list.',
                         suggestions=['Show unpaid invoices'])
        before, offset, focus = previous['next_before'], previous['next_offset'], previous['focus']
        if before is None and not offset:
            return Reply('That is the end of the balances I checked.', suggestions=['Show unpaid invoices'])
    try:
        pin, day, items, cursor, partial = _read(conversation, scope, before)
    except PermissionDenied:
        return Reply('I need current access to Finance payment records in this workspace to check balances.',
                     suggestions=['What do I have left to do?'])
    if focus == 'late':
        items = [item for item in items if item[3] is None or item[3] > 0]
    if focus == 'part':
        items = [item for item in items if not item[2] or item[4] == 'part-paid']
    shown = items[offset:offset+PAGE]
    within = offset + len(shown) < len(items)
    more = within or cursor is not None
    title = {'all': 'Unpaid invoices', 'late': 'Overdue invoices', 'part': 'Part-paid invoices'}[focus]
    lead = f'PSL payment records · {day:%d %B %Y}. '
    if not shown:
        lead += 'I found no matching balances in this check.'
    else:
        lead += 'These are the records I could check. I’ve marked amounts or due dates that still need verification.'
    lines, links = [lead], []
    for i, (text, url, *_) in enumerate(shown, 1):
        lines.append(f'{i}. {text}')
        links.append(link(f'Open record {i}', url))
    if more or partial:
        lines.append('This is part of the register. The counts cover only the rows shown.')
    if not shown or partial:
        links.append(link('Payment records', '/finance/payments'))
    state = dict(pin=pin, mode='balances', focus=focus, before=before,
                 next_before=before if within else cursor, next_offset=offset+len(shown) if within else 0)
    metrics = [metric('Open balances', sum(item[2] for item in shown), 'Verified rows shown'),
               metric('Overdue', sum(bool(item[3]) for item in shown), 'Verified rows shown'),
               metric('Needs checking', sum(item[3] is None for item in shown), 'Amount or age unavailable')]
    return Reply('\n\n'.join(lines), title=title, status='Partial check' if more or partial else 'Checked',
                 state=state, metrics=metrics, links=links[:PAGE], suggestions=[
                     *(['Next balances'] if more else []), 'Show my invoices', 'Check receivables for last month'])
