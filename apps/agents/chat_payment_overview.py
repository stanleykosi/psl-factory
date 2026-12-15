"""Read unpaid PSL invoices through the Finance payments service, without inferring receipts or due dates."""
import re
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Max
from django.utils import timezone

from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import payments_overview as payments
from apps.finance.reminder_models import PaymentReminderReceipt
from .chat_types import Reply, link, metric, money


MORE = {'next', 'show more', 'next page', 'next balances', 'more balances'}
PAGE = 6
PRIORITIES = re.compile(r'(?:(?:please|chidi|can you|could you) ){0,3}(?:who (?:do|should) (?:we|i) '
                        r'(?:chase|follow up (?:with|on))(?: first)?|(?:prepare|show|make|draft)(?: me)? '
                        r'(?:our|my|the|a) (?:payment |collection |invoice )?follow up list|'
                        r'(?:our )?(?:cash|collection|collections) priorities(?: for this week)?)(?: please)?')
OVERDUE = re.compile(r'(?:(?:please|chidi|tell me|show me) ){0,3}(?:what (?:s|is) (?:still )?(?:overdue|past due)'
                     r'(?: and since when)?|who owes us (?:and )?for how long|who (?:s|is) overdue|'
                     r'which (?:customers|clients) are (?:overdue|past due) on (?:psl )?invoices)'
                     r'(?: today| right now| please)?')


def request(q, previous):
    if PRIORITIES.fullmatch(q) or OVERDUE.fullmatch(q):
        return True
    if previous.get('mode') == 'balances' and q in MORE:
        return True
    return bool(re.fullmatch(
        r'(?:(?:chidi|please|could you|can you|would you|have we got|do we have|are there|are|'
        r'show me|show|list|check|give me|which|what|how many|any|all|our|my|the|of|psl) ){0,12}'
        r'(?:(?:unpaid|outstanding|overdue|part paid|past due) (?:customer )?invoices?'
        r'|invoices? (?:are |is |still )*(?:unpaid|outstanding|overdue|part paid|past due|left to collect))'
        r'(?: today| right now| please)?', q))


def _deliveries(rows):
    # Rely on the payment service's per-invoice reminder grant. A pending
    # dispatch, failed attempt or saved draft is never proof of delivery.
    allowed = [row['issue_id'] for row in rows if row.get('reminder')]
    if not allowed:
        return {}
    receipts = PaymentReminderReceipt.objects.filter(
        dispatch__draft__issue_id__in=allowed, delivered=True,
    ).values('dispatch__draft__issue_id').annotate(count=Count('pk'), latest=Max('created_at'))
    return {r['dispatch__draft__issue_id']: (r['count'], timezone.localdate(r['latest'])) for r in receipts}


def _subtotal(shown, focus):
    # Only total the rows actually listed, separately by currency and tax basis.
    grouped = {}
    with localcontext() as context:
        context.prec = 512
        for item in shown:
            if item['owed'] is None or (focus == 'late' and not item['age']):
                continue
            key = item['currency'], item['basis']
            grouped[key] = grouped.get(key, Decimal(0)) + Decimal(item['owed'])
    if not grouped:
        return ''
    label = 'Verified overdue' if focus == 'late' else 'Verified outstanding'
    parts = [f"{money(currency, total)} ({basis.replace('_', ' ')})" for (currency, basis), total in grouped.items()]
    return label + ' on this page · ' + ' · '.join(parts)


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
    delivered = _deliveries(rows)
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
        due = row['invoice_state'].get('due_date')
        if due is not None:
            timing = f'Due {due:%d %b %Y} · {timing}'
        text = f"{who} · {row['reference']}\n{amount} · {timing}"
        reminder = ''
        if row.get('reminder'):
            n, last = delivered.get(row['issue_id'], (0, None))
            label = 'Test delivery confirmations' if conversation.case.synthetic else 'Reminders delivered'
            text += f'\n{label} · {n}' + (f' · last confirmed {last:%d %b %Y}' if last else '')
            if row.get('has_draft'):
                text += ' · Check pending reminder'
            if re.fullmatch(r'PSL-INV-\d{4}-\d{4,}', row['reference']):
                reminder = ('Check reminder status ' if row.get('has_draft') else 'Draft payment reminder ') + row['reference']
        items.append(dict(text=text, url=row['records'], age=age, key=row['key'], reminder=reminder,
                          currency=row['currency'], basis=row['basis'], owed=str(row['owed']) if known else None))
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
    if PRIORITIES.fullmatch(q):
        focus = 'priority'
    elif OVERDUE.fullmatch(q) or re.search('overdue|past due', q):
        focus = 'late'
    else:
        focus = 'part' if 'part paid' in q else 'all'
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
        items = [item for item in items if item['age'] is None or item['age'] > 0]
    if focus == 'part':
        items = [item for item in items if item['owed'] is None or item['key'] == 'part-paid']
    if focus in ('late', 'priority'):
        # This is a reading order within the current scan, never a collection decision.
        items = sorted(items, key=lambda r: (r['age'] is None, -(r['age'] or 0), r['currency'], r['basis'],
                                             Decimal(r['owed']).copy_negate() if r['owed'] is not None else Decimal(0)))
    shown = items[offset:offset+PAGE]
    within = offset + len(shown) < len(items)
    more = within or cursor is not None
    title = {'all': 'Unpaid invoices', 'late': 'Overdue invoices', 'part': 'Part-paid invoices',
             'priority': 'Suggested payment follow-ups'}[focus]
    lead = f'PSL payment records · {day:%d %B %Y}. '
    if not shown:
        lead += 'I found no matching balances in the PSL records I could check.'
    elif focus == 'priority':
        lead += ('I’d review the longest overdue invoices first. For ties I listed the larger balance first '
                 'within the same currency and amount basis. I haven’t contacted anyone.')
    elif focus == 'late' and not any(item['age'] for item in shown):
        lead += 'I can’t confirm any overdue balance on this page. The entries below still need checking.'
    else:
        lead += 'Here’s what remains after the payments Finance has applied.'
    lines, links = [lead], []
    if subtotal := _subtotal(shown, focus):
        lines.append(subtotal)
    first_reminder = ''
    for i, item in enumerate(shown, 1):
        if item['age'] and item['reminder'] and not first_reminder:
            first_reminder = item['reminder']
        label = 'Needs checking · ' if item['age'] is None else ''
        lines.append(f"{i}. {label}{item['text']}")
        links.append(link(f'Open record {i}', item['url']))
    if more or partial:
        lines.append('This is part of the register. The order, amounts and counts cover only the records shown.')
    if not shown or partial:
        links.append(link('Payment records', '/finance/payments'))
    state = dict(pin=pin, mode='balances', focus=focus, before=before,
                 next_before=before if within else cursor, next_offset=offset+len(shown) if within else 0)
    metrics = [metric('Open balances', sum(item['owed'] is not None for item in shown), 'Verified rows shown'),
               metric('Overdue', sum(bool(item['age']) for item in shown), 'Verified rows shown'),
               metric('Needs checking', sum(item['age'] is None for item in shown), 'Amount or age unavailable')]
    ideas = ['Next balances'] if more else []
    if first_reminder:
        ideas.append(first_reminder)
    if focus == 'late' and shown:
        ideas.append('Prepare the follow-up list')
    from .chat_books import can_read
    if can_read(conversation):
        ideas.append('Who owes us in QuickBooks?')
    ideas.extend(['Show my invoices', 'Check receivables for last month'])
    return Reply('\n\n'.join(lines), title=title, status='Partial check' if more or partial else 'Checked',
                 state=state, metrics=metrics, links=links[:PAGE], suggestions=ideas[:4])
