"""Chidi’s signed-SOW billing and reviewed usage invoice tools.

Ordinary invoice preparation and factory review stay on their existing lines. These
operations use the Finance services in process, never a model-selected URL or a
recipient supplied in chat. Every proposal and resulting card is scoped afresh.
"""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import short_payments
from apps.core.factory_api.invoice_dispatch import printable
from apps.core.models import Case
from apps.core.presentation import workspace_name
from apps.core.read_budget import limit_queries
from apps.core.services import lock_case
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import invoice_sends, invoice_state, signed_billing
from apps.finance.fixed_charge import preparation_access
from apps.finance.models import InvoiceDelivery, InvoiceIssue, InvoiceNumber, InvoiceSend
from apps.identity.factory_access import readable_cases
from apps.identity.services import can, require
from apps.policy.short_payment_validators import TREATMENTS

from . import chat_finance_desk as desk, chat_finance_readings as readings, chat_invoice_lookup, chat_invoice_reminders as reminders
from .chat_line_inputs import project
from .chat_line_tools import Stop, Unavailable, cache_read, cases, command_text, invoke, normal, say_day
from .chat_types import Reply, link, metric, money


READERS = reminders.READERS + desk.READERS + readings.READERS + (short_payments.detail,)
NUMBER = re.compile(r'\bpsl inv (\d{4}) (\d{4,})\b')
BASE = ('case.read', 'finance.read')
DELIVER = (invoice_sends.ACTION,)
# The native payment and correction services require a signed billing stage.
SHORT = {'shortfall', 'short_review'}
USAGE_ACTIONS = frozenset({'status', 'pdf', 'email', 'manual', 'settle'} | SHORT)
REVIEW_CORRECTION = ('finance.correction.review', 'evidence.add')
REVIEW_REPLACEMENT = ('finance.invoice.review', 'evidence.add')
ACTIONS = {
    'stages': ('Signed billing stages', ()),
    'status': ('Invoice status', ()),
    'shortfall': ('Short payment', ('finance.short_payment.read',)),
    'short_review': ('Review short payment', ('finance.short_payment.read', 'finance.short_payment.decide')),
    'pdf': ('Invoice PDF', ()),
    'email': ('Email an invoice', DELIVER),
    'manual': ('Record a manual send', DELIVER),
    'settle': ('Check an invoice email', DELIVER),
    'payment': ('Record an invoice payment', ('finance.cash.record', 'finance.cash.verify', 'finance.cash.assign',
                                              'finance.cash.allocate', 'evidence.add')),
    'correction': ('Request a full void', ('finance.invoice.correction.draft', 'evidence.add')),
    'void': ('Apply an approved void', ('finance.invoice.correct',)),
    'replacement': ('Prepare a replacement', ('finance.invoice.draft', 'finance.billing.prepare')),
    'issue': ('Issue an approved replacement', ('finance.invoice.issue', 'finance.invoice.deliver')),
    **{verb + '_' + kind: (verb.capitalize() + ' ' + kind, rights)
       for verb in ('approve', 'reject', 'return')
       for kind, rights in (('correction', REVIEW_CORRECTION), ('replacement', REVIEW_REPLACEMENT))},
}


def command(q):
    """Only specific billing intents. Leave generic bank, report and factory commands alone."""
    def has(pattern):
        return re.search(r'\b(?:' + pattern + r')\b', q) is not None

    if (has('short payment|invoice shortfall|underpayment|underpaid|paid short')
            and not has('quickbooks|supplier|vendor|payroll|forecast|report')):
        return 'short_review' if has('review|decide|treat|resolve') else 'shortfall'
    if reminders.command(q):
        return 'reminder'
    if readings.command(q):
        return 'finance_reading'
    if desk.command(q):
        return 'finance_desk'
    if chat_invoice_lookup.question(q):
        return 'status'
    number = has('psl inv')
    if has('billing stages?|signed (?:sow )?billing|signed (?:sow )?invoices|sow billing schedule') and not number:
        return 'stages'
    if not (number or has('invoice|invoices|approved void|billing correction')):
        return ''
    if has('replacement|replace'):
        for verb in ('approve', 'reject', 'return'):
            if has(verb):
                return verb + '_replacement'
        if has('issue|release'):
            return 'issue'
        if has('prepare|draft|make|create|replace|start'):
            return 'replacement'
    if has('void|correction|correct'):
        for verb in ('approve', 'reject', 'return'):
            if has(verb):
                return verb + '_correction'
        if has('apply|execute|complete'):
            return 'void'
        if has('void|request|start|prepare|correct|draft'):
            return 'correction'
    if has('settle|reconcile|resolve') and has('email|send|delivery'):
        return 'settle'
    if has('record|log|register|mark') and has('sent|send|delivery|emailed'):
        return 'manual'
    if has('payment|receipt') and has('record|log|received|register') and (
            number or has('invoice payment|payment against (?:this |the )?invoice|signed sow')):
        return 'payment'
    if has('download|export|get a copy|show (?:the )?pdf') or has('pdf') and not has('email|send'):
        return 'pdf'
    explicit_email = has('email|resend|send .* to (?:the )?client') or number and has('send')
    if explicit_email and not has('check|status|was|did|show|review|approval|reminder|summary'):
        return 'email'
    if (number or has('signed (?:sow )?invoice|invoice status|invoice balance|invoice email|invoice delivery')
            or has('usage invoices?') and has('show|list|check|find|view|status|balance')):
        if not has('draft|prepare|start|create|generate|approve|issue|release'):
            return 'status'
    return ''


def _work_invoice(conversation, action, source):
    from .chat_line_invoice_state import resolve
    target = source.get('invoice_target')
    redraft = action == 'replacement' and bool(target) and len(target) == 2 and target[1] is None
    return resolve(conversation, source, replacement=redraft or action in (
        'approve_replacement', 'reject_replacement', 'return_replacement', 'issue'))


def _check_source(f, source):
    try:
        case_id, issue_id = _work_invoice(f.conversation, f.state['action'], source)
        if f.state.get('issue_id') and (f.state.get('case_id'), f.state['issue_id']) != (case_id, issue_id):
            raise Unavailable('The invoice on this work changed. Check its progress before continuing.')
    except Unavailable as exc:
        raise Stop(Reply(exc.message, title='Invoice handoff', status='Check progress first',
                         suggestions=[f"Check work #{source['work_id']}", 'Show my work'])) from exc
    f.state.update(case_id=case_id, issue_id=issue_id, invoice_source=source)


def plan(f, previous):
    first = normal(command_text(f.text))
    action = command(first)
    f.state.update(action=action, line='', request_key=f.key)
    if action == 'reminder':
        return reminders.plan(f, previous, reminders.command(first))
    if action == 'finance_desk':
        return desk.plan(f, previous, desk.command(first))
    if action == 'finance_reading':
        return readings.plan(f, previous, readings.command(first))
    if action == 'stages':
        if (previous.get('flow') == 'billing_receipt' and previous.get('case_id')
                and first in ('show billing stages', 'show signed billing') and not f.raw.get('project')):
            f.state['case_id'] = previous['case_id']
        return
    if re.search(r'\busage invoices?\b', first):
        f.state['invoice_kind'] = 'usage'
    elif re.search(r'\bsigned (?:sow )?invoices?\b', first):
        f.state['invoice_kind'] = signed_billing.KIND
    if action == 'email' and '@' in f.text:
        f.state['entered_address'] = True
    numbers = NUMBER.findall(first)
    lookup = chat_invoice_lookup.question(first) if action == 'status' else {}
    if lookup:
        if 'number' in lookup:
            f.state['number'] = lookup['number']
        else:
            f.state['lookup'] = lookup
    elif 'psl inv' in first:
        f.state['number'] = 'PSL-INV-' + '-'.join(numbers[0]) if len(numbers) == 1 else ''
    elif 'project' not in f.raw and not re.search(r'\b(?:other|another|different|all|list|for|on|in|from)\b|\d', first):
        if (previous.get('flow') == 'billing_receipt' or action in SHORT and previous.get('flow') == 'payment_receipt') and previous.get('issue_id'):
            for name in ('case_id', 'issue_id'):
                f.state[name] = previous[name]
        elif (previous.get('flow') in ('track', 'action', 'status') and previous.get('line') == 'pmo-finance/v1'
              and previous.get('work_id')):
            _check_source(f, {key: previous[key] for key in ('flow', 'case_id', 'work_id', 'line', 'invoice_target')
                              if key in previous})


def _projects(conversation):
    actor = conversation.actor
    return cases(conversation).filter(pk__in=readable_cases(actor).values('pk')).filter(
        pk__in=granted(actor, BASE).values('pk'))


def _require(actor, case, action):
    for permission in BASE + ACTIONS[action][1]:
        require(actor, case, permission)


def _kinds(action):
    return (signed_billing.KIND, 'usage') if action in USAGE_ACTIONS else (signed_billing.KIND,)


def _issues(conversation, action):
    return InvoiceIssue.objects.filter(
        invoice__case__in=_projects(conversation), invoice__preparation__kind__in=_kinds(action),
        number__tenant=conversation.case.tenant, number__synthetic=conversation.case.synthetic,
    ).select_related('number', 'invoice__case', 'invoice__preparation__coverage').order_by('-pk')


def _options(conversation, action, *, ids=None, number=None, term=None, kind=None, lookup=None):
    invoices = _issues(conversation, action)
    if kind:
        invoices = invoices.filter(invoice__preparation__kind=kind)
    if ids is not None:
        invoices = invoices.filter(pk__in=ids)
    if number:
        invoices = invoices.filter(number__number=number)
    elif action == 'status' and lookup:
        if lookup.get('suffix'):
            invoices = invoices.filter(number__number__endswith='-' + lookup['suffix'])
        elif lookup.get('client'):
            invoices = invoices.filter(invoice__preparation__coverage__customer__iexact=lookup['client'])
            if lookup.get('order'):
                invoices = invoices.order_by('created_at', 'pk')
                if lookup['order'] != 'first':
                    invoices = invoices.reverse()
    if term:
        invoices = invoices.filter(invoice__case__title__icontains=term)
    allowed, found = {}, []
    with limit_queries(700):
        for row in invoices[:60]:
            case = row.invoice.case
            if case.pk not in allowed:
                try:
                    _require(conversation.actor, case, action)
                except PermissionDenied:
                    allowed[case.pk] = False
                else:
                    allowed[case.pk] = True
            if allowed[case.pk]:
                preparation_access(conversation.actor, row.invoice.preparation)
                found.append(row)
    return found


def current(conversation, state):
    action = state.get('action')
    if action == 'reminder':
        return reminders.current(conversation, state)
    if action == 'finance_desk':
        return desk.current(conversation, state)
    if action == 'finance_reading':
        return readings.current(conversation, state)
    if conversation.persona != 'chidi' or action not in ACTIONS:
        return False
    cid, pk = state.get('case_id'), state.get('issue_id')
    if state.get('invoice_source') and _work_invoice(conversation, action, state['invoice_source']) != (cid, pk):
        return False
    if state.get('attachments') and action != 'payment':
        return False
    if pk:
        def selected():
            matches = _options(conversation, 'status', ids=[pk])
            if matches and str(matches[0].invoice.case_id) == cid:
                return matches[0]
            return None

        issue = cache_read(conversation, ('billing', cid, pk), selected)
        if not issue or issue.invoice.preparation.kind not in _kinds(action):
            return False
        for permission in ACTIONS[action][1]:
            if not cache_read(conversation, ('billing-access', cid, permission),
                              lambda name=permission: can(conversation.actor, issue.invoice.case, name)):
                return False
        if (state.get('flow') == 'billing_receipt' and not state.get('held')
                and (action == 'pdf' or action == 'status' and state.get('pin'))):
            if not cache_read(conversation, ('billing-pdf', pk, state.get('pin')),
                              lambda: _matches_pdf(conversation.actor, issue, state)):
                return False
        return issue.invoice.case
    if action == 'stages':
        ids = [cid] if cid else state.get('option_cases', [])
        visible = cache_read(conversation, ('billing-projects', tuple(ids)),
                             lambda: list(_projects(conversation).filter(pk__in=ids)))
        return visible[0] if visible and len(visible) == len(ids) else False
    if state.get('flow') == 'billing_receipt':
        return False
    ids = state.get('option_invoices', [])
    return not ids or cache_read(conversation, ('billing-choices', action, tuple(ids)),
                                 lambda: len(_options(conversation, action, ids=ids)) == len(ids))


def receipt(f, issue, text, status, suggestions=(), metrics=(), **extra):
    state = dict(flow='billing_receipt', action=f.state['action'], key=f.key, case_id=str(f.case.pk), **extra)
    if issue:
        state['issue_id'] = issue.pk
    return Reply(text, state=state, title=f.title, status=status, links=f.links,
                 suggestions=list(suggestions), metrics=list(metrics))


def _stages(f):
    project(f, '', rows=_projects(f.conversation).order_by('title', 'pk'))
    _require(f.actor, f.case, 'stages')
    f.links = [link('Project billing', f'/projects/{f.case.pk}/money')]
    with limit_queries(700):
        rows, facts = invoice_state.billing(f.case)
    if not rows:
        return receipt(f, None, 'I couldn’t verify a signed statement of work with billing stages for this project. '
                       'Check the signed agreement before preparing an invoice.', 'Signed agreement needed')
    lines = [f"{facts['reference']} · signed {say_day(facts['signed_on'])}"]
    suggestions = []
    for row in rows:
        state = row['state']
        label = 'Issued' if state['code'] == 'sent' else state['label']
        ref = row['invoice_reference']
        detail = state['detail']
        if state['code'] == 'draft':
            detail = 'Check the current Finance review before issue.'
            suggestions.append('Review my invoices')
        elif state['code'] == 'ready':
            suggestions.append('Prepare an invoice from a signed SOW' if row['on_signing']
                               else 'Prepare an invoice from a completed milestone')
        elif ref and NUMBER.fullmatch(normal(ref)):
            suggestions.append(f'Check invoice {ref}')
        name = f"{row['position']}. {row['name']} · {money(row['currency'], row['amount'])} · {label}"
        lines.append(name + (f' · {ref}' if ref else '') + '\n' + detail)
    metrics = [metric(label, money(facts['currency'], facts[key])) for label, key in (
        ('Signed value', 'contract'), ('Invoiced', 'invoiced'), ('Paid', 'paid'), ('Left to invoice', 'left_to_invoice'))]
    return receipt(f, None, '\n\n'.join(lines), 'Signed agreement', list(dict.fromkeys(suggestions))[:4], metrics)


def _select(f):
    selected = None
    action, kind = f.state['action'], f.state.get('invoice_kind')
    if 'project' in f.raw:
        f.state['search'] = f.raw.pop('project')[:120]
        for name in ('case_id', 'issue_id', 'attachments', 'invoice_source'):
            f.state.pop(name, None)
        f.values.clear()
        f.pins.clear()
    if not f.state.get('issue_id'):
        number = f.state.pop('number', None)
        if f.waiting == 'invoice':
            match = NUMBER.fullmatch(normal(f.text))
            if match:
                number = 'PSL-INV-' + '-'.join(match.groups())
        lookup = f.state.get('lookup') if action == 'status' and not f.state.get('search') else None
        options = _options(f.conversation, action, number=number, term=f.state.get('search'), kind=kind,
                           lookup=lookup)
        if not options or number == '':
            f.state.pop('search', None)
            eligible = 'an issued' if action in USAGE_ACTIONS else 'a signed billing stage'
            f.ask('invoice', f'I couldn’t match {eligible} invoice you can use for this step. '
                  'Give its complete PSL-INV number or say “cancel”.', suggestions=['Cancel'])
        if number or lookup and f.waiting != 'invoice' and (lookup.get('order') or len(options) == 1):
            # Short numbers may repeat across years. Present the choices unless the match is unique.
            selected = options[0]
        else:
            rows = [(row.pk, f'{row.number.number} · {row.invoice.preparation.coverage.customer} · '
                     f'{workspace_name(row.invoice.case)}', row.number.number, row.invoice.reference,
                     row.invoice.preparation.coverage.customer, row.invoice.case.title) for row in options]
            f.state['option_invoices'] = [r[0] for r in rows]
            key = f.choose('invoice', 'Invoice', rows, auto=False,
                           prompt='Which issued invoice? Choose a number below or give the full PSL-INV number. '
                           'For a correction or replacement, choose the original.')
            f.facts.pop()
            selected = next(r for r in options if r.pk == key)
        f.state.pop('option_invoices', None)
        f.state.pop('lookup', None)
        f.state.update(case_id=str(selected.invoice.case_id), issue_id=selected.pk)
    case_id = f.state['case_id']
    issue = selected or _issues(f.conversation, action).filter(pk=f.state['issue_id'], invoice__case_id=case_id).first()
    if not issue or kind and issue.invoice.preparation.kind != kind:
        raise PermissionDenied
    f.case = issue.invoice.case
    _require(f.actor, f.case, action)
    preparation_access(f.actor, issue.invoice.preparation)
    f.title += ' · ' + issue.number.number
    f.links = [link('Project billing', f'/projects/{case_id}/money')]
    f.facts.extend([('Invoice', f'{issue.number.number} · {issue.invoice.preparation.coverage.customer}'),
                    ('Project', workspace_name(f.case)), ('Amount', money(issue.invoice.currency, issue.invoice.amount))])
    return issue


def _amount_facts(invoice, info):
    """A reviewed zero tax amount is different from a signed stage with no tax applied."""
    values = info['amounts']
    if values['basis'] == 'itemised':
        return [('Net', money(invoice.currency, values['net'])), ('Tax', money(invoice.currency, values['tax']))]
    if values['basis'] == 'not_applied':
        return [('Tax', 'Not applied')]
    return []


def _actions(delivery):
    if not delivery:
        return []
    status = (delivery['latest'] or {}).get('status')
    if status == 'unknown':
        return ['Reconcile invoice email']
    if status == 'pending':
        return []
    email = ['Email this invoice'] if delivery['configured'] and delivery['address'] else []
    return [*email, 'Record manual invoice send']


def _status(f, issue, info):
    status = invoice_state.of_invoice(issue.invoice)
    code = status['code']
    label = 'Issued' if code == 'sent' else status['label']
    currency = issue.invoice.currency
    text = [f'{issue.number.number} · {issue.invoice.preparation.coverage.customer} · {workspace_name(f.case)}',
            status['detail']]
    metrics = [metric('Invoiced', money(currency, issue.invoice.amount))]
    metrics.extend(metric(k, v) for k, v in _amount_facts(issue.invoice, info))
    if code == 'voided':
        current = InvoiceNumber.objects.filter(replaces=issue.number, issue__invoice__case=f.case).first()
        if current:
            text.append(f'Current replacement · {current.number}')
    else:
        metrics.extend([metric('Paid', money(currency, status['paid'])), metric('Balance', money(currency, status['owed']))])
    delivery = info['delivery']
    latest = delivery and delivery['latest']
    if latest:
        outcome = dict(InvoiceSend.STATUSES)[latest['status']]
        how = dict(InvoiceSend.HOW)[latest['how']]
        text.append(f'Latest client send · {outcome} · {how} · {say_day(latest["date"])}')
        if latest['status'] == 'unknown':
            text.append('Check the sent mailbox and reconcile the email before any retry.')
    elif delivery:
        registered = InvoiceDelivery.objects.filter(invoice=issue.invoice, job__status='confirmed').exists()
        text.append(('The internal register has this invoice.' if registered else 'Internal delivery needs confirmation.')
                    + ' I found no recorded send to the client.')
    if info['hold'] or not info['pdf']:
        if info['hold'] and code != 'voided':
            text.append(info['hold'])
        return receipt(f, issue, '\n'.join(text), 'Voided' if code == 'voided' else 'On hold', metrics=metrics, held=True)
    document = invoice_sends.document(issue)
    copy = delivery['copy'] if delivery else invoice_sends.sent_before(issue)
    dates = [f"Issued {document['issued_on']}"]
    if document['due_on']:
        dates.append(f"Due {document['due_on']}")
    text.insert(1, ' · '.join([document['description'] or 'Invoice', *dates]))
    if document['replaces']:
        text.append(f"Replaces {document['replaces']}")
    _invoice_link(f, issue)
    suggestions = ['Download invoice PDF', *_actions(delivery)]
    if (status['owed'] and status['owed'] > 0 and status['paid'] and status['paid'] > 0
            and can(f.actor, f.case, 'finance.short_payment.read')):
        suggestions.insert(1, 'Check short payment')
    if (issue.invoice.preparation.kind == signed_billing.KIND and status['owed'] is not None
            and status['owed'] > 0 and can(f.actor, f.case, 'finance.cash.record')):
        suggestions.append('Record invoice payment')
    if status['owed'] is not None and status['owed'] > 0 and can(f.actor, f.case, 'finance.reminder.read'):
        suggestions.append('Check reminder status')
    return receipt(f, issue, '\n'.join(text), label, suggestions, metrics, pin=_pdf_pin(issue, copy, document))


def _invoice_link(f, issue):
    f.links.insert(0, link('Download invoice PDF', f'/api/v1/assistant/turns/{f.key}/invoice.pdf', True))
    if issue.invoice.case.kind == 'project':
        f.links.insert(1, link('Open invoice', f'/finance/invoices/{f.case.pk}/{issue.invoice_id}'))


def _pdf_pin(issue, copy, document=None):
    return digest([issue.pk, document or invoice_sends.document(issue), copy])


def _matches_pdf(actor, issue, state):
    if not state.get('pin') or state.get('held'):
        return False
    info = printable(actor, issue.invoice, issue)
    return bool(info['pdf'] and not info['hold'] and state['pin'] == _pdf_pin(issue, invoice_sends.sent_before(issue)))


def download(conversation, state):
    from .assistant import check

    if (state.get('flow') != 'billing_receipt' or state.get('action') not in ('pdf', 'status')
            or not state.get('pin') or conversation.persona != 'chidi'):
        raise PermissionDenied
    check(conversation.actor, conversation)
    with transaction.atomic():
        case = Case.objects.select_for_update().filter(pk=state.get('case_id'),
                                                        pk__in=_projects(conversation).values('pk')).first()
        if not case:
            raise PermissionDenied
        _require(conversation.actor, case, 'pdf')
        issue = _issues(conversation, 'pdf').filter(pk=state.get('issue_id'), invoice__case=case).first()
        if not issue:
            raise PermissionDenied
        preparation_access(conversation.actor, issue.invoice.preparation)
        # Mail completion updates the existing send without changing the case revision.
        list(issue.sends.select_for_update().filter(status__in=['pending', 'unknown']).values_list('pk', flat=True))
        if not _matches_pdf(conversation.actor, issue, state):
            raise PermissionDenied
        return invoice_sends.pdf(conversation.actor, case.pk, issue.pk)


def _short_payment(f, issue):
    ids = (str(f.case.pk), issue.pk)
    panel = f.read(short_payments.detail, *ids)
    balance = panel['balance']
    currency = balance['currency']
    paid = money(currency, balance['received'])
    owed = money(currency, balance['owed'])
    suggestions = ['Check invoice status']
    if not balance['short_payment']:
        return receipt(f, issue, f'{issue.number.number} has no verified partial payment with an open balance. '
                       'Check the invoice status and allocations before deciding how to proceed.',
                       'No active shortfall', suggestions, reads=f.state['reads'])
    summary = f"{issue.number.number} · {issue.invoice.preparation.coverage.customer}\n{paid} applied. {owed} still owed."
    history = next((row for row in panel['history'] if row['current_position']), None)
    if history:
        summary += f"\nLatest decision for this balance · {TREATMENTS[history['treatment']]}"
    if not panel['treatments'] or f.state['action'] == 'shortfall':
        if panel['correction_pending']:
            summary += '\nResolve the pending correction before reviewing the shortfall.'
        elif panel['treatments']:
            summary += '\nYou can review this payment. A decision leaves the outstanding balance in place.'
            suggestions.insert(0, 'Review short payment')
        else:
            summary += '\n' + panel['rule']
        return receipt(f, issue, summary, 'Part paid', suggestions, reads=f.state['reads'])

    f.facts.extend([('Applied', paid), ('Still owed', owed)])
    allocation = f.choose('allocation', 'Allocated payment', [
        (row['id'], f"{row['reference']} · {money(currency, row['amount'])}", row['reference'])
        for row in panel['allocations']], prompt=summary + '\nWhich allocated payment should this decision cover?')
    treatment = f.choose('treatment', 'Decision', [(row['value'], row['label']) for row in panel['treatments']],
                         auto=False, prompt=summary + '\nWhich decision do you want to record?')
    reason = f.field('reason', 'Reason', 'What evidence supports this decision?', max_len=2000)
    body = dict(action='decide', revision=panel['revision'], position=panel['position'],
                allocation_id=allocation, treatment=treatment, reason=reason)
    f.confirm('Confirm short payment decision', body,
              'I’ll record this decision under your name. The debt stays open. Nothing will be released or sent.')
    saved = invoke(f.actor, short_payments.command, *ids, body=body)
    checked = invoke(f.actor, short_payments.detail, *ids)
    if (checked['position'] != panel['position'] or not any(
            row['id'] == saved['id'] and row['current_position'] and row['treatment'] == treatment
            and row['allocation_id'] == allocation for row in checked['history'])):
        raise Unavailable('Check the current decision history before trying again.')
    return receipt(f, issue, f'{issue.number.number} · Decision #{saved["id"]} recorded · {TREATMENTS[treatment]}.\n'
                   f'{owed} remains owed. No release or client message was triggered.',
                   'Decision recorded', ['Check short payment', *suggestions])


def apply(f):
    action = f.state['action']
    if action == 'reminder':
        return reminders.apply(f)
    if action == 'finance_desk':
        return desk.apply(f)
    if action == 'finance_reading':
        return readings.apply(f)
    if (f.conversation.persona != 'chidi' or action not in ACTIONS
            or f.state.get('attachments') and action != 'payment'):
        raise PermissionDenied
    f.title = ACTIONS[action][0]
    if f.waiting and f.state.get('invoice_source') and 'project' not in f.raw:
        _check_source(f, f.state['invoice_source'])
    if action == 'stages':
        return _stages(f)
    issue = _select(f)
    if action in SHORT:
        with transaction.atomic():
            return _short_payment(f, issue)
    delivery = None
    if action in USAGE_ACTIONS:
        info = printable(f.actor, issue.invoice, issue)
        delivery = info['delivery']
        # A native hold rules out new copies and sends, but an earlier uncertain
        # send must still be reconcilable by an authorised person.
        if action == 'status' or (info['hold'] or not info['pdf']) and not (action == 'settle' and delivery):
            return _status(f, issue, info)
        facts = _amount_facts(issue.invoice, info)
        if action == 'pdf':
            copy = delivery['copy'] if delivery else invoice_sends.sent_before(issue)
            _invoice_link(f, issue)
            return receipt(f, issue, f'{issue.number.number} · {money(issue.invoice.currency, issue.invoice.amount)}\n'
                           + ('A send is on file. This PDF is marked COPY.' if copy else 'This PDF is ready to download.'),
                           'Copy' if copy else 'Original', _actions(delivery) or ['Check invoice status'],
                           [metric(k, v) for k, v in facts], pin=_pdf_pin(issue, copy))
        if not delivery:
            raise PermissionDenied
        f.facts.extend(facts)
    from . import chat_line_billing_effects as effects

    try:
        if action == 'email':  # SMTP must run only after the reservation has committed.
            return effects.email(f, issue, delivery)
        with transaction.atomic():
            f.case = lock_case(f.actor, f.case.pk, 'finance.read', f.case.revision)
            _require(f.actor, f.case, action)
            return effects.apply(f, issue, delivery)
    except ValidationError as exc:
        raise Unavailable('Finance couldn’t verify the current source, policy or approval for this step. '
                          'Check project billing and the last recorded result before trying again.') from exc
