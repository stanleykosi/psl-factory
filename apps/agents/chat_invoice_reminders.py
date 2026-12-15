"""Chidi's payment reminders. Only the native reminder service can reserve delivery or record a receipt."""
import re
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from adapters.reminders import ATTACHMENT_LIMIT
from apps.core.factory_api import reminders as api
from apps.core.presentation import workspace_name
from apps.core.read_budget import limit_queries
from apps.finance import reminders as native
from apps.finance.models import InvoiceIssue
from apps.finance.reminder_models import PaymentReminderDispatch, PaymentReminderMailboxMessage
from apps.identity.factory_access import readable_cases
from apps.identity.services import can

from .chat_line_tools import ZONE, Unavailable, attachment, cache_read, cases, command_text, display, invoke, normal, parse_when
from .chat_types import Reply, link, metric

READERS = (api.detail,)
PROMPTS = {
    'status': 'Check reminder status', 'draft': 'Draft payment reminder', 'send': 'Release payment reminder',
    'schedule': 'Schedule payment reminder', 'set_aside': 'Set aside reminder',
    'cancel_schedule': 'Cancel reminder schedule', 'check_mailbox': 'Check reminder mailbox',
    'confirm': 'Record reminder delivery',
}
CHANNELS = {'manual_evidence': 'Manual channel', 'synthetic_mailbox': 'Test mailbox', 'synthetic_inbox': 'Test inbox'}
EXTRA = re.compile(r'(?:^|[\n;,]\s*)(subject|message|wording|scheduled for|send at|outcome|reference|evidence|reason)\s*[:=]\s*', re.I)
LABEL = {'wording': 'message', 'scheduled for': 'schedule_at', 'send at': 'schedule_at', 'evidence': 'evidence_id'}


def command(q):
    if not re.search(r'\breminders?\b|\bremind (?:the )?(?:client|customer) (?:about|to pay)\b', q):
        return ''
    if re.search(r'\b(?:quick ?books?|qbo|personal|meetings?|tasks?|deadlines?|bid|project update)\b', q):
        return ''
    if re.search(r'\b(?:mailbox|inbox|reconcile)\b', q):
        return 'check_mailbox'
    if re.search(r'\b(?:cancel|stop|unschedule)\b', q):
        return 'cancel_schedule'
    if re.search(r'\b(?:set aside|discard|withdraw)\b', q):
        return 'set_aside'
    if re.search(r'\b(?:confirm|record|log|mark)\b', q) and re.search(r'\b(?:delivery|outcome|receipt|delivered)\b', q):
        return 'confirm'
    if re.search(r'\b(?:status|history|show|check|list|preview|was|did|when|view|read)\b', q):
        return 'status'
    if re.search(r'\b(?:schedule|plan)\b', q):
        return 'schedule'
    if re.search(r'\b(?:draft|prepare|write|compose|edit|create|update|remind)\b', q):
        return 'draft'
    if re.search(r'\b(?:send|resend|email|release)\b', q):
        return 'send'
    return 'status' if re.search(r'\b(?:invoice|payment|billing|reminders)\b', q) else ''


def plan(f, previous, op):
    first = command_text(f.text)
    f.state['reminder'] = op
    matches = re.findall(r'\b(?:PSL[- ]INV[- ]\d{4}[- ]\d{4,}|INV[-/][\w./-]+)\b', first, re.I)
    if len(matches) == 1:
        f.state['target'] = matches[0].replace(' ', '-')
    elif (not matches and previous.get('flow') == 'billing_receipt' and previous.get('issue_id')
          and not re.search(r'\b(?:another|different|other|list|all|for|from)\b|\d', first, re.I) and 'project' not in f.raw):
        f.state.update(case_id=previous['case_id'], issue_id=previous['issue_id'])
    if '@' in first:
        f.state['entered_address'] = True


def _issues(conversation, *, ids=None, target='', project=''):
    actor = conversation.actor
    scope = cases(conversation).filter(pk__in=readable_cases(actor).values('pk'))
    items = InvoiceIssue.objects.select_related('invoice__case', 'invoice__preparation__coverage', 'number').filter(
        invoice__case__in=scope)
    if ids is not None:
        items = items.filter(pk__in=ids)
    if target:
        items = items.filter(Q(invoice__reference__iexact=target) | Q(number__number__iexact=target))
    if project:
        items = items.filter(invoice__case__title__icontains=project)
    # The historical invoice register also contains issues without a PSL number.
    # Use the same contact and fixed-contract access checks as the reminder screen.
    permitted, rows = {}, []
    with limit_queries(700):
        for issue in items.order_by('-pk')[:50]:
            case = issue.invoice.case
            if case.pk not in permitted:
                try:
                    native.exact(actor, case, issue.pk)
                except (PermissionDenied, ValidationError):
                    permitted[case.pk] = False
                else:
                    permitted[case.pk] = True
            if permitted[case.pk]:
                rows.append(issue)
    return rows


def current(conversation, state):
    if conversation.persona != 'chidi' or state.get('reminder') not in PROMPTS:
        return False
    pk = state.get('issue_id')
    ids = [pk] if pk else state.get('option_invoices', [])
    if not ids:
        return not state.get('attachments') and state.get('flow') == 'billing'
    rows = cache_read(conversation, ('payment-reminders', tuple(ids)), lambda: _issues(conversation, ids=ids))
    if len(rows) != len(ids):
        return False
    if not pk:
        return not state.get('attachments')
    case = rows[0].invoice.case
    if str(case.pk) != state.get('case_id'):
        return False
    if state.get('attachments') and (state['reminder'] != 'draft' or len(state['attachments']) != 1):
        return False
    return case


def _select(f):
    if 'project' in f.raw:
        if f.state.get('attachments'):
            raise PermissionDenied
        f.state.update(search=f.raw.pop('project')[:120], issue_id=None)
        f.values.clear()
        f.pins.clear()
    pk = f.state.get('issue_id')
    target = f.state.get('target', '')
    if not pk and f.waiting == 'invoice' and re.fullmatch(r'(?:PSL[- ]INV[- ]\d{4}[- ]\d{4,}|INV[-/][\w./-]+)', f.text, re.I):
        target = f.text.replace(' ', '-')
    options = _issues(f.conversation, ids=[pk] if pk else None, target=target, project=f.state.get('search', ''))
    if pk:
        if not options or str(options[0].invoice.case_id) != f.state['case_id']:
            raise PermissionDenied
        issue = options[0]
    elif target and len(options) == 1:
        issue = options[0]
    else:
        if not options:
            f.state.pop('target', None)
            f.state.pop('search', None)
            f.ask('invoice', 'I couldn’t find an issued invoice with reminder access here. '
                  'Give the full invoice reference or say “cancel”.', suggestions=['Cancel'])
        choices = []
        for row in options:
            ref = row.invoice.reference
            number = row.number.number if hasattr(row, 'number') else ref
            customer = row.invoice.preparation.coverage.customer
            choices.append((row.pk, f'{number} · {customer} · {workspace_name(row.invoice.case)}',
                            ref, number, customer, row.invoice.case.title))
        f.state['option_invoices'] = [item[0] for item in choices]
        chosen = f.choose('invoice', 'Invoice', choices, auto=False, prompt='Which issued invoice should I follow up on?')
        f.facts.pop()
        issue = next(row for row in options if row.pk == chosen)
    f.state.pop('option_invoices', None)
    f.case = issue.invoice.case
    f.state.update(case_id=str(f.case.pk), issue_id=issue.pk)
    number = issue.number.number if hasattr(issue, 'number') else issue.invoice.reference
    f.title = 'Payment reminder · ' + number
    f.links = [link('Open payment reminder', f'/finance/payments/{f.case.pk}/invoices/{issue.pk}/reminder')]
    f.facts.extend([('Invoice', number), ('Project', workspace_name(f.case))])
    return issue


def _pending(data):
    return next((row for row in data['history'] if row['dispatch'] and not row['dispatch']['receipt']), None)


def _active(data):
    row = next(iter(data['history']), None)
    return row if row and not row['set_aside'] and not row['dispatch'] else None


def _when(value):
    return parse_datetime(value).astimezone(ZONE).strftime('%d %b %Y, %H:%M Lagos time')


def _dispatch_status(delivery):
    receipt = delivery['receipt']
    if receipt:
        if (delivery['mode'] == 'synthetic_mailbox' and delivery['scheduled_for'] and not receipt['delivered']
                and receipt['reference'] == 'Scheduled release cancelled'):
            return 'Schedule cancelled'
        return 'Delivery confirmed' if receipt['delivered'] else 'Not delivered'
    if delivery['scheduled_for'] and parse_datetime(delivery['scheduled_for']) > timezone.now():
        return 'Scheduled for ' + _when(delivery['scheduled_for'])
    return 'Delivery unconfirmed'


def _can_cancel(f, delivery):
    if not (delivery['mode'] == 'synthetic_mailbox' and delivery['scheduled_for']
            and can(f.actor, f.case, 'finance.reminder.send')):
        return False
    try:
        _, rules = native._settings(f.case)
    except ValidationError:
        return False
    return (f.actor.pk in rules['sender_ids'] and
            not PaymentReminderMailboxMessage.objects.filter(dispatch_id=delivery['id']).exists())


def _status(f, data, note='', *, held=False):
    latest = next(iter(data['history']), None)
    pending, active = _pending(data), _active(data)
    contact, balance, timing = data['recipient'], data['balance'], data['timing']
    status = 'No draft'
    parts, offers = [note] if note else [], []
    if contact and contact['email']:
        parts.append(f"Billing contact · {contact['name']} · {contact['email']}")
    else:
        parts.append('Finance needs a billing contact with an email address.')
    if timing and timing['earliest_date']:
        parts.append('Earliest permitted follow-up · ' + timing['earliest_date'])
    if pending:
        delivery = pending['dispatch']
        status = _dispatch_status(delivery)
        parts.append(f"Reminder v{pending['number']} · {CHANNELS[delivery['mode']]} · {status}")
        if delivery['mode'] == 'manual_evidence':
            parts.append('The manual release needs an exact channel receipt. No email was sent by the factory.')
            if data['can_confirm']:
                offers.append(PROMPTS['confirm'])
        elif delivery['mode'] == 'synthetic_mailbox':
            if data['can_confirm']:
                offers.append(PROMPTS['check_mailbox'])
            if _can_cancel(f, delivery):
                offers.append(PROMPTS['cancel_schedule'])
    elif latest and latest['dispatch']:
        delivery = latest['dispatch']
        status = _dispatch_status(delivery)
        parts.append(f"Reminder v{latest['number']} · {CHANNELS[delivery['mode']]} · {status}")
        if delivery['receipt']:
            parts.append('Receipt · ' + display(delivery['receipt']['reference']))
    elif latest and latest['set_aside']:
        status = 'Draft set aside'
    if latest and not latest['dispatch'] and not pending:
        # A newer draft never erases evidence for an earlier release.
        prior = next((item for item in data['history'] if item['dispatch'] and item['dispatch']['receipt']), None)
        if prior:
            delivery = prior['dispatch']
            parts.append(f"Reminder v{prior['number']} · {_dispatch_status(delivery)} · "
                         + display(delivery['receipt']['reference']))
    if active:
        if not pending:
            status = 'Draft on hold' if data['hold'] else 'Draft saved'
        parts.append(f"Draft v{active['number']} · {active['subject']}\n{active['message']}")
        if data['hold'] and data['hold'] != note:
            parts.append(data['hold'])
        if data['mode'] and not pending:
            offers.append(PROMPTS['send'])
        if data['can_schedule'] and not pending:
            offers.append(PROMPTS['schedule'])
        if data['can_prepare']:
            offers.append(PROMPTS['set_aside'])
    if not pending and data['can_prepare'] and contact and contact['email'] and Decimal(balance['owed']) > 0:
        offers.append(PROMPTS['draft'])
    if not latest:
        parts.append('There’s no reminder on file for this invoice.')
    state = dict(flow='billing_receipt', action='reminder', reminder='status', case_id=str(f.case.pk), issue_id=data['issue_id'])
    return Reply('\n\n'.join(parts), title=f.title, status='On hold' if held else status, state=state, links=f.links,
                 suggestions=offers or [PROMPTS['status']],
                 metrics=[metric('Outstanding', f"{balance['currency']} {balance['owed']}"),
                          metric('Due date', balance['due_date'] or 'Unknown')])


def _fields(f):
    # Only the user's labelled changes can alter the native suggested wording.
    supplied = list(EXTRA.finditer(f.text))
    for index, match in enumerate(supplied):
        field = match[1].lower()
        name = LABEL.get(field, field)
        end = supplied[index + 1].start() if index + 1 < len(supplied) else len(f.text)
        f.clear(name)
        f.raw[name] = f.text[match.end():end].strip()
        f.edited = True


def _pdf(f, data):
    files = f.state.get('attachments', [])
    saved = data['attachments']
    choice = f.state.get('pdf_method')
    if f.waiting == 'pdf_method' and not files:
        choice = {'no attachment': 'none', 'skip': 'none', 'use a saved pdf': 'existing'}.get(normal(f.text))
    if files:
        choice = 'upload'
    if choice == 'none':
        f.state['pdf_method'] = choice
        f.facts.append(('Invoice PDF', 'None'))
        return None
    if choice == 'existing' and saved:
        f.state['pdf_method'] = choice
        pk = f.choose('pdf_id', 'Invoice PDF', [(r['id'], f"{r['label']} · #{r['id']}", r['label']) for r in saved],
                      auto=False, prompt='Which of your private PDFs belongs to this issued invoice?')
        upload = attachment(f.actor, f.case, pk)
        f.state.setdefault('files', {})['invoice_pdf'] = [pk, upload.sha256]
        return pk
    if choice == 'upload' and len(files) == 1:
        upload = attachment(f.actor, f.case, files[0])
        if (upload.name.lower().endswith('.pdf') and 0 < upload.size <= ATTACHMENT_LIMIT
                and any(row['id'] == upload.pk for row in saved)):
            f.state['files'] = {'invoice_pdf': [upload.pk, upload.sha256]}
            f.facts.append(('Invoice PDF', f'{display(upload.name)} · #{upload.pk}'))
            return upload.pk
    f.state.pop('attachments', None)
    # A new private upload changes the server picker. No proposal or attachment
    # has been approved here. The selected file is SHA-pinned on the next turn.
    f.state.pop('reads', None)
    can_attach = can(f.actor, f.case, 'evidence.add')
    prompt = ('Attach one checked invoice PDF up to 1 MiB and 50 pages, or say “No attachment”.' if can_attach else
              'Choose “No attachment” to continue without an invoice PDF.')
    recipient, balance = data['recipient'], data['balance']
    prompt = f"{recipient['name']} · {recipient['email']} · {balance['currency']} {balance['owed']} outstanding\n\n" + prompt
    f.ask('pdf_method', prompt, suggestions=['No attachment'] + (['Use a saved PDF'] if saved and can_attach else []),
          upload=can_attach)


def _draft(f, data):
    if not data['can_prepare']:
        raise Unavailable('Preparing a reminder requires Finance reminder preparation access for this project.')
    contact = data['recipient']
    if not contact or not contact['email']:
        raise Unavailable('Record a billing contact with an email address first.')
    if Decimal(data['balance']['owed']) <= 0:
        raise Unavailable('There is no positive outstanding balance to follow up.')
    previous = _active(data)
    if f.state.get('request_key') == f.key and previous and re.search(r'\b(?:edit|update)\b', normal(command_text(f.text))):
        f.state['editing'] = previous['id']
    if f.state.get('editing') and (not previous or previous['id'] != f.state['editing']):
        raise Unavailable('The draft you wanted to edit changed. Check its current wording first.')
    subject = previous['subject'] if f.state.get('editing') else data['suggested_subject']
    message = previous['message'] if f.state.get('editing') else data['suggested_message']
    for key in ('subject', 'message'):
        if key in f.raw:
            f.values[key] = f.raw.pop(key)
    subject = f.values.get('subject', subject)
    message = f.values.get('message', message)
    if not subject or len(subject) > 180 or '\n' in subject or '\r' in subject or not message or len(message) > 10000:
        raise Unavailable('Use a one-line subject of up to 180 characters and a nonempty reminder message.')
    pdf = _pdf(f, data)
    body = dict(revision=data['revision'], subject=subject, message=message, attachment_id=pdf, attachment_checked=bool(pdf))
    f.facts.extend([('To', f"{contact['name']} · {contact['email']}"), ('Subject', subject), ('Message', message)])
    effect = 'I’ll save this wording as a draft only. To change it, reply with “subject:” or “message:” and the new wording.'
    if pdf:
        effect += ' Confirm only if you checked that the selected PDF belongs to this exact issued invoice.'
    f.confirm('Confirm checked reminder PDF' if pdf else 'Confirm reminder draft', body, effect, durable=bool(pdf))
    return body


def _release(f, issue, data, op):
    current = _active(data)
    if not current:
        raise Unavailable('There’s no unsent draft to use. Check the latest receipt before preparing a new version.')
    if op == 'set_aside':
        if not data['can_prepare']:
            raise Unavailable('Setting a draft aside requires Finance reminder preparation access.')
        reason = f.field('reason', 'Reason', 'Why should this draft be set aside?', max_len=1000)
        body = dict(action=op, revision=data['revision'], draft_id=current['id'], reason=reason)
        f.facts.extend([('Draft version', current['number']), ('Subject', current['subject']), ('Message', current['message'])])
        f.confirm('Confirm setting aside', body, 'I’ll set aside this unsent draft and retain its history.')
        return body
    if _pending(data) or (data['timing'] or {}).get('awaiting_receipt'):
        raise Unavailable('Resolve the earlier release before any new reminder. I won’t retry a delivery.')
    if op == 'schedule' and not data['can_schedule']:
        raise Unavailable('Scheduling is unavailable for this draft and sender.')
    if op == 'send' and not data['mode']:
        raise Unavailable(data['hold'] or 'The current draft is not eligible for release.')
    at = None
    body = dict(action='send', revision=data['revision'], draft_id=current['id'])
    if op == 'schedule':
        stamp = f.field('schedule_at', 'Scheduled for',
                        'When should the test mailbox receive it? Give a future date and time in Lagos.', parse=parse_when)
        at = parse_datetime(stamp)
        body['scheduled_for'] = stamp
    # The current recipient shown elsewhere can differ from the exact one
    # saved on a draft. Bind this release to the reviewed revision and balance.
    draft = native._latest(issue, current['id'])
    cfg, settings = native.send_ready(f.actor, f.case, issue, draft, scheduled_for=at)
    mode = settings['mode']
    f.facts.extend([('Draft version', draft.number), ('To', f'{draft.contact.name} · {draft.contact.email}'),
                    ('Channel', CHANNELS[mode]), ('Subject', draft.subject), ('Message', draft.body),
                    ('Invoice PDF', display(draft.attachment.name) if draft.attachment_id else 'None')])
    if mode == 'manual_evidence':
        effect = 'I’ll reserve this draft for manual delivery. You’ll need the approved channel and its receipt. No email goes out from here.'
    else:
        effect = 'I’ll reserve this version for the test channel only. Delivery still needs a verified receipt.'
    f.confirm('Confirm reminder schedule' if at else 'Confirm reminder release', [cfg.pk, draft.sha256, body], effect)
    return body


def _recover(f, issue, data, op):
    opened = _pending(data)
    if not opened:
        raise Unavailable('There’s no outstanding release in the current reminder history.')
    dispatch = opened['dispatch']
    row = PaymentReminderDispatch.objects.select_related('draft__contact').get(
        pk=dispatch['id'], draft_id=opened['id'], draft__issue=issue)
    body = dict(action=op, dispatch_id=row.pk)
    f.facts.extend([('Reminder version', row.draft.number), ('Original recipient', row.draft.contact.email),
                    ('Channel', CHANNELS[row.mode]), ('Subject', row.draft.subject)])
    if op == 'cancel_schedule':
        if not _can_cancel(f, dispatch):
            raise Unavailable('This schedule can’t be cancelled. Check whether the mailbox already accepted the message.')
        body['revision'] = data['revision']
        f.facts.append(('Scheduled for', _when(dispatch['scheduled_for'])))
        phrase = 'Confirm reminder cancellation'
        effect = 'I’ll cancel this scheduled test release if it hasn’t reached the mailbox.'
    elif not data['can_confirm']:
        raise Unavailable('A configured Finance receipt recorder needs to verify this outcome.')
    elif op == 'check_mailbox':
        if row.mode != 'synthetic_mailbox':
            raise Unavailable('A mailbox check is only available for a release to the test mailbox.')
        phrase = 'Confirm mailbox check'
        effect = 'I’ll look for the original message and verify any matching receipt. I won’t send another copy.'
    else:
        if row.mode != 'manual_evidence':
            raise Unavailable('Only a manual release accepts a channel evidence record.')
        delivered = f.choose('outcome', 'Outcome', [(True, 'Delivered'), (False, 'Confirmed undelivered', 'Not delivered')],
                             prompt='What did the approved delivery channel confirm?')
        ref = f.field('reference', 'Channel reference', 'What is the exact delivery reference on that receipt?', max_len=160)
        proof = f.choose('evidence_id', 'Evidence',
                         [(r['id'], f"{r['label']} · #{r['id']}", str(r['id'])) for r in data['receipt_proofs']],
                         auto=False, prompt='Which channel record identifies this reminder, recipient and outcome?',
                         empty='The approved channel receipt needs to be recorded as evidence on this project first.')
        body.update(revision=data['revision'], delivered=delivered, reference=ref, evidence_id=proof)
        phrase = 'Confirm reminder outcome'
        effect = 'I’ll validate the evidence against the original release before recording the delivery outcome.'
    f.confirm(phrase, [body, row.draft.sha256, str(row.operation_key)], effect)
    return body


def apply(f):
    op = f.state.get('reminder')
    if f.conversation.persona != 'chidi' or op not in PROMPTS or f.state.get('attachments') and op != 'draft':
        raise PermissionDenied
    _fields(f)
    issue = _select(f)
    key = (str(f.case.pk), issue.pk)
    data = f.read(api.detail, *key)
    if op == 'status':
        return _status(f, data)
    if f.state.get('entered_address') or any(name in f.raw for name in ('email', 'where', 'to', 'sent_to')):
        return _status(f, data, 'I can only use the billing contact recorded for this invoice.', held=True)
    amount = data['balance']
    f.facts.append(('Outstanding', f"{amount['currency']} {amount['owed']}"))
    try:
        if op == 'draft':
            body = _draft(f, data)
        elif op in ('send', 'schedule', 'set_aside'):
            body = _release(f, issue, data, op)
        else:
            body = _recover(f, issue, data, op)
        result = invoke(f.actor, api.draft if op == 'draft' else api.command, *key, body=body)
    except ValidationError as exc:
        return _status(f, data, exc.messages[0], held=True)
    except Unavailable as exc:
        if exc.status < 500:
            return _status(f, data, exc.message, held=True)
        return _status(f, invoke(f.actor, api.detail, *key), 'I couldn’t verify that request. Check the record before retrying.', held=True)
    fresh = invoke(f.actor, api.detail, *key)
    if op == 'draft':
        found = any(item['id'] == result['id'] for item in fresh['history'])
    elif op == 'set_aside':
        found = any(item['id'] == body['draft_id'] and item['set_aside'] for item in fresh['history'])
    else:
        dispatch = result.get('dispatch')
        pk = dispatch['id'] if dispatch else body['dispatch_id']
        found = any(item['dispatch'] and item['dispatch']['id'] == pk and
                    (not result['receipt'] or item['dispatch']['receipt'] == result['receipt']) for item in fresh['history'])
    if not found:
        return _status(f, fresh, 'I couldn’t verify the result. Check the original reminder before retrying.', held=True)
    note = 'I checked the original mailbox entry without sending another message.' if op == 'check_mailbox' else ''
    return _status(f, fresh, note)
