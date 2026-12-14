"""Chidi's signed-SOW billing tools. Invoice numbers refer only to native issued stages.

Ordinary invoice preparation and factory review stay on their existing lines. These
operations use the Finance services in process, never a model-selected URL or a
recipient supplied in chat. Every proposal and resulting card is scoped afresh.
"""
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.models import Case
from apps.core.presentation import workspace_name
from apps.core.read_budget import limit_queries
from apps.core.services import lock_case
from apps.core.workbench import granted
from apps.documents.contracts import digest
from apps.finance import corrections, invoice_sends, invoice_state, signed_billing
from apps.finance.fixed_charge import preparation_access
from apps.finance.models import InvoiceDelivery, InvoiceIssue, InvoiceNumber
from apps.identity.factory_access import readable_cases
from apps.identity.services import can, require

from .chat_line_inputs import project
from .chat_line_tools import Unavailable, cache_read, cases, normal, say_day
from .chat_types import Reply, link, metric


READERS = ()  # No API GET calls. current() guards the service-level reads.
NUMBER = re.compile(r'\bpsl inv (\d{4}) (\d{4,})\b')
BASE = ('case.read', 'finance.read')
DELIVER = (invoice_sends.ACTION,)
REVIEW_CORRECTION = ('finance.correction.review', 'evidence.add')
REVIEW_REPLACEMENT = ('finance.invoice.review', 'evidence.add')
ACTIONS = {
    'stages': ('Signed billing stages', ()),
    'status': ('Invoice status', ()),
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
    if number or has('signed (?:sow )?invoice|invoice status|invoice balance|invoice email|invoice delivery'):
        if not has('draft|prepare|start|create|generate|approve|issue|release'):
            return 'status'
    return ''


def plan(f, previous):
    first = normal(re.split(r'[;\n]', f.text, maxsplit=1)[0])
    action = command(first)
    f.state.update(action=action, line='', request_key=f.key)
    if action == 'stages':
        if (previous.get('flow') == 'billing_receipt' and previous.get('case_id')
                and first in ('show billing stages', 'show signed billing') and not f.raw.get('project')):
            f.state['case_id'] = previous['case_id']
        return
    if action == 'email' and '@' in f.text:
        f.state['entered_address'] = True
    numbers = NUMBER.findall(first)
    if 'psl inv' in first:
        f.state['number'] = 'PSL-INV-' + '-'.join(numbers[0]) if len(numbers) == 1 else ''
    elif (previous.get('flow') == 'billing_receipt' and previous.get('issue_id')
          and not f.raw.get('project') and not re.search(r'\b(?:other|another|different|for|on|in|from)\b|\d', first)):
        for name in ('case_id', 'issue_id'):
            f.state[name] = previous[name]


def _projects(conversation):
    actor = conversation.actor
    return cases(conversation).filter(pk__in=readable_cases(actor).values('pk')).filter(
        pk__in=granted(actor, BASE).values('pk'))


def _require(actor, case, action):
    for permission in BASE + ACTIONS[action][1]:
        require(actor, case, permission)


def _issues(conversation):
    return InvoiceIssue.objects.filter(
        invoice__case__in=_projects(conversation), invoice__preparation__kind=signed_billing.KIND,
        number__tenant=conversation.case.tenant, number__synthetic=conversation.case.synthetic,
    ).select_related('number', 'invoice__case', 'invoice__preparation__coverage').order_by('-pk')


def _options(conversation, action, *, ids=None, number=None, term=None):
    invoices = _issues(conversation)
    if ids is not None:
        invoices = invoices.filter(pk__in=ids)
    if number:
        invoices = invoices.filter(number__number=number)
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
    if conversation.persona != 'chidi' or action not in ACTIONS:
        return False
    cid, pk = state.get('case_id'), state.get('issue_id')
    if state.get('attachments') and action != 'payment':
        return False
    if pk:
        def selected():
            matches = _options(conversation, 'status', ids=[pk])
            if matches and str(matches[0].invoice.case_id) == cid:
                return matches[0]
            return None

        issue = cache_read(conversation, ('billing', cid, pk), selected)
        if not issue:
            return False
        for permission in ACTIONS[action][1]:
            if not cache_read(conversation, ('billing-access', cid, permission),
                              lambda name=permission: can(conversation.actor, issue.invoice.case, name)):
                return False
        if state.get('flow') == 'billing_receipt' and action == 'pdf':
            if not cache_read(conversation, ('billing-pdf', pk, state.get('pin')),
                              lambda: _matches_pdf(issue, state)):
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


def money(currency, value):
    return f'{currency} {Decimal(value):,.2f}' if value is not None else 'Awaiting reconciliation'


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
    if 'project' in f.raw:
        f.state['search'] = f.raw.pop('project')[:120]
        for name in ('case_id', 'issue_id', 'attachments'):
            f.state.pop(name, None)
        f.values.clear()
        f.pins.clear()
    if not f.state.get('issue_id'):
        number = f.state.pop('number', None)
        if f.waiting == 'invoice':
            match = NUMBER.fullmatch(normal(f.text))
            if match:
                number = 'PSL-INV-' + '-'.join(match.groups())
        options = _options(f.conversation, f.state['action'], number=number, term=f.state.get('search'))
        if not options or number == '':
            f.state.pop('search', None)
            f.ask('invoice', 'I couldn’t match one signed invoice you can use for this step. '
                  'Give its complete PSL-INV number or say “cancel”.', suggestions=['Cancel'])
        if number:
            selected = options[0]  # Number is unique per organisation and classification.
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
        f.state.update(case_id=str(selected.invoice.case_id), issue_id=selected.pk)
    case_id = f.state['case_id']
    issue = selected or _issues(f.conversation).filter(pk=f.state['issue_id'], invoice__case_id=case_id).first()
    if not issue:
        raise PermissionDenied
    f.case = issue.invoice.case
    _require(f.actor, f.case, f.state['action'])
    preparation_access(f.actor, issue.invoice.preparation)
    f.title += ' · ' + issue.number.number
    f.links = [link('Project billing', f'/projects/{case_id}/money')]
    f.facts.extend([('Invoice', f'{issue.number.number} · {issue.invoice.preparation.coverage.customer}'),
                    ('Project', workspace_name(f.case)), ('Amount', money(issue.invoice.currency, issue.invoice.amount))])
    return issue


def _status(f, issue):
    status = invoice_state.of_invoice(issue.invoice)
    code = status['code']
    label = 'Issued' if code == 'sent' else status['label']
    currency = issue.invoice.currency
    text = [f'{issue.number.number} · {issue.invoice.preparation.coverage.customer} · {workspace_name(f.case)}',
            status['detail']]
    metrics = [metric('Invoiced', money(currency, issue.invoice.amount))]
    if code == 'voided':
        suggestions = ['Show billing stages']
        current = InvoiceNumber.objects.filter(replaces=issue.number, issue__invoice__case=f.case).first()
        if current:
            text.append(f'Current replacement · {current.number}')
            suggestions.insert(0, f'Check invoice {current.number}')
        elif can(f.actor, f.case, 'finance.invoice.draft'):
            suggestions.append('Prepare replacement invoice')
        return receipt(f, issue, '\n'.join(text), label, suggestions, metrics)
    metrics.extend([metric('Paid', money(currency, status['paid'])), metric('Balance', money(currency, status['owed']))])
    send = issue.sends.order_by('-pk').first()
    suggestions = ['Download invoice PDF']
    if send:
        text.append(f'Latest client send · {send.get_status_display()} · {send.get_how_display()} · {say_day(send.sent_on)}')
    else:
        registered = InvoiceDelivery.objects.filter(invoice=issue.invoice, job__status='confirmed').exists()
        text.append(('The internal register has this invoice.' if registered else 'Internal delivery needs confirmation.')
                    + ' I found no recorded send to the client.')
    if can(f.actor, f.case, invoice_sends.ACTION):
        if send and send.status == 'unknown':
            suggestions.append('Reconcile invoice email')
        elif not send or send.status != 'pending':
            suggestions.extend(['Email this invoice', 'Record manual invoice send'])
    if status['owed'] is not None and status['owed'] > 0 and can(f.actor, f.case, 'finance.cash.record'):
        suggestions.append('Record invoice payment')
    return receipt(f, issue, '\n'.join(text), label, suggestions, metrics)


def _pdf_pin(issue):
    return digest([issue.pk, invoice_sends.document(issue), invoice_sends.sent_before(issue)])


def _matches_pdf(issue, state):
    return bool(state.get('pin') and not corrections.state(issue)['voided'] and state['pin'] == _pdf_pin(issue))


def download(conversation, state):
    from .assistant import check

    if state.get('flow') != 'billing_receipt' or state.get('action') != 'pdf' or conversation.persona != 'chidi':
        raise PermissionDenied
    check(conversation.actor, conversation)
    with transaction.atomic():
        case = Case.objects.select_for_update().filter(pk=state.get('case_id'),
                                                        pk__in=_projects(conversation).values('pk')).first()
        if not case:
            raise PermissionDenied
        _require(conversation.actor, case, 'pdf')
        issue = _issues(conversation).filter(pk=state.get('issue_id'), invoice__case=case).first()
        if not issue:
            raise PermissionDenied
        # Mail completion updates the existing send without changing the case revision.
        list(issue.sends.select_for_update().filter(status__in=['pending', 'unknown']).values_list('pk', flat=True))
        if not _matches_pdf(issue, state):
            raise PermissionDenied
        return invoice_sends.pdf(conversation.actor, case.pk, issue.pk)


def apply(f):
    action = f.state['action']
    if (f.conversation.persona != 'chidi' or action not in ACTIONS
            or f.state.get('attachments') and action != 'payment'):
        raise PermissionDenied
    f.title = ACTIONS[action][0]
    if action == 'stages':
        return _stages(f)
    issue = _select(f)
    if action == 'status':
        return _status(f, issue)
    if action == 'pdf':
        if corrections.state(issue)['voided']:
            return receipt(f, issue, 'That invoice was voided. Choose the current replacement.', 'Voided',
                           ['Show billing stages'])
        copy = invoice_sends.sent_before(issue)
        f.links.insert(0, link('Download invoice PDF', f'/api/v1/assistant/turns/{f.key}/invoice.pdf', True))
        actions = (['Record manual invoice send', 'Email this invoice'] if can(f.actor, f.case, invoice_sends.ACTION)
                   else ['Check invoice status'])
        return receipt(f, issue, f'{issue.number.number} · {money(issue.invoice.currency, issue.invoice.amount)}\n'
                       + ('A send is on file. This PDF is marked COPY.' if copy else 'This PDF is ready to download.'),
                       'Copy' if copy else 'Original', actions,
                       pin=_pdf_pin(issue))
    from . import chat_line_billing_effects as effects

    try:
        if action == 'email':  # SMTP must run only after the reservation has committed.
            return effects.email(f, issue)
        with transaction.atomic():
            f.case = lock_case(f.actor, f.case.pk, 'finance.read', f.case.revision)
            _require(f.actor, f.case, action)
            return effects.apply(f, issue)
    except ValidationError as exc:
        raise Unavailable('Finance couldn’t verify the current source, policy or approval for this step. '
                          'Check project billing and the last recorded result before trying again.') from exc
