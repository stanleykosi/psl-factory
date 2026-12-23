"""Client sends, explicit mailbox reconciliation and signed-stage payment recording."""
import re
from datetime import date
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import ValidationError
from django.utils import timezone

from adapters import invoice_email
from apps.finance import cash, corrections, invoice_sends, invoice_state, payment_records
from apps.finance.models import InvoiceSend
from apps.finance.psl_invoice_rules import FINANCE, RECEIPT_SOURCE
from apps.identity.services import can
from apps.policy.services import active_component, reference_values

from .chat_line_billing import money, receipt
from .chat_line_tools import SKIP, Unavailable, file_for, normal, parse_day, say_day
from .chat_types import metric


def confirm(f, issue, phrase, text, *, durable=False, **sources):
    f.confirm(phrase, dict(action=f.state['action'], request=f.state['request_key'], issue=issue.pk,
                           invoice=issue.sha256, revision=f.case.revision, actor=f.actor.pk,
                           values=f.values, sources=sources), text, durable=durable)


def _day(text):
    day = parse_day(text)
    if day > timezone.localdate():
        raise ValueError
    return day.isoformat()


def _send_state(f, issue, delivery):
    latest = delivery['latest']
    if latest and latest['status'] == 'pending':
        return receipt(f, issue, 'An email is still pending. Check the original send with Finance before '
                       'taking another action. I won’t send a duplicate.', 'Sending', ['Check invoice status'])
    if latest and latest['status'] == 'unknown':
        return receipt(f, issue, 'The mail server didn’t confirm the last email. Check the sent mailbox for '
                       f'{issue.number.number} before reconciling this send.', 'Check the mailbox',
                       ['Reconcile invoice email'])
    return None


def _document(f, issue, delivery):
    document = invoice_sends.document(issue)
    label = 'Service' if issue.invoice.preparation.kind == 'usage' else 'Billing stage'
    f.facts.extend([('PDF', 'Copy' if delivery['copy'] else 'Original'), (label, document['description']),
                    ('Due', document['due_on'] or 'No due date recorded')])


def email(f, issue, delivery):
    hold = _send_state(f, issue, delivery)
    if hold:
        return hold
    if (f.state.get('entered_address') or '@' in f.text
            or any(key in f.raw for key in ('email', 'to', 'sent_to', 'where', 'contact_name'))):
        return receipt(f, issue, 'I can email only the recorded client contact. Ask to email this invoice '
                       'without entering another address, or correct the billing contact first.',
                       'Use the recorded contact', ['Email this invoice', 'Download invoice PDF'])
    name, address = delivery['recipient'], delivery['address']
    if not delivery['configured'] or not address:
        reason = invoice_email.NOT_SET_UP if not delivery['configured'] else (
            'I couldn’t find a client email for this invoice. Check the billing contact or use the PDF.')
        return receipt(f, issue, reason, 'Email unavailable', ['Download invoice PDF', 'Record manual invoice send'])
    _document(f, issue, delivery)
    f.facts.append(('Client contact', f'{name} · {address}'))
    confirm(f, issue, 'Confirm invoice email',
            'I’ll email this PDF to the recorded client contact. This sends a real message.',
            durable=True, dispatch=delivery['revision'])
    from .chat_operations import EXTERNAL_DISPATCH, begin_effect
    begin_effect(EXTERNAL_DISPATCH, f.case.pk)
    row = invoice_sends.send_email(f.actor, f.case.pk, issue.pk, operation_key=UUID(f.key),
                                   expected=delivery['revision'], expected_case=f.case.revision)
    if row.status == 'sent':
        description = 'a copy of' if row.copy else 'invoice'
        return receipt(f, issue, f'The mail server accepted {description} {issue.number.number} for {address}.',
                       'Sent', ['Check invoice status', 'Download invoice PDF'], send_id=row.pk)
    if row.status == 'failed':
        return receipt(f, issue, 'The email wasn’t sent. Check the mail setup or download the PDF for manual delivery.',
                       'Not sent', ['Download invoice PDF', 'Check invoice status'], send_id=row.pk)
    return receipt(f, issue, f'The mail server didn’t confirm the email to {address}. '
                   'Check the sent mailbox before recording the outcome. I won’t resend it automatically.',
                   'Check the mailbox', ['Reconcile invoice email'], send_id=row.pk, uncertain_effect=True)


def _manual(f, issue, delivery):
    hold = _send_state(f, issue, delivery)
    if hold:
        return hold
    _document(f, issue, delivery)
    how = f.choose('how', 'Method', [(key, label, key) for key, label in InvoiceSend.HOW],
                   prompt='How did you send the invoice?')
    who = f.field('sent_to', 'Sent to', 'Who did you send it to?', max_len=160)
    day = f.field('sent_on', 'Date sent', 'When was it sent? Give today or an earlier date.', parse=_day,
                  suggestions=['Today', 'Yesterday'])
    where = f.field('where', 'Address', 'Which address or destination did you use? Say “skip” if it isn’t needed.',
                    max_len=300, skip=True, suggestions=['Skip'])
    if date.fromisoformat(day) < timezone.localdate(issue.created_at):
        f.clear('sent_on')
        f.ask('sent_on', 'The delivery cannot predate the issued invoice. When did you send it?')
    confirm(f, issue, 'Confirm manual send', 'I’ll record the delivery you already made. No email will be sent.',
            dispatch=delivery['revision'])
    row = invoice_sends.record_sent(f.actor, f.case.pk, issue.pk, how, who, date.fromisoformat(day), where or '',
                                    expected=delivery['revision'])
    return receipt(f, issue, f'I recorded your delivery of {issue.number.number} to {row.sent_to} '
                   f'on {say_day(row.sent_on)} · {row.get_how_display()}.',
                   'Copy recorded' if row.copy else 'Send recorded', ['Check invoice status', 'Download invoice PDF'],
                   send_id=row.pk)


def _settle(f, issue, delivery):
    latest = delivery['latest']
    row = None
    if latest and latest['status'] == 'unknown':
        row = issue.sends.filter(pk=latest['id'], case=f.case, kind='email', status__in=['pending', 'unknown']).first()
    if row is None or invoice_sends._status(row) != 'unknown':
        return receipt(f, issue, 'I found no email awaiting mailbox confirmation. A pending send must finish '
                       'before its outcome can be reconciled.', 'No unsettled result', ['Check invoice status'])
    f.facts.extend([('To', row.address), ('Email dated', say_day(row.sent_on)),
                    ('Document', 'Copy' if row.copy else 'Original')])
    result = f.choose('outcome', 'Mailbox finding', [('sent', 'Sent'), ('failed', 'Not sent')],
                      prompt=f'After checking the sent mailbox for {issue.number.number} to {row.address} '
                             f'on {say_day(row.sent_on)}, what did you verify? If unsure, cancel.')
    note = f.field('note', 'Mailbox evidence', 'What did you find in the mailbox? Include the supporting reference.',
                   max_len=300)
    confirm(f, issue, 'Confirm email reconciliation', 'I’ll record your verified outcome. This won’t send another email.',
            send=row.pk, pdf=row.pdf_sha256, dispatch=delivery['revision'])
    settled = invoice_sends.settle(f.actor, f.case.pk, row.pk, result == 'sent', note, issue_id=issue.pk)
    return receipt(f, issue, f'Your mailbox check is recorded for {issue.number.number}. '
                   f'You confirmed “{settled.get_status_display()}”.', 'Reconciled', ['Check invoice status'],
                   send_id=settled.pk)


def _payment_authority(f, issue):
    """Mirror the native same-person path only where all four cash steps allow it."""
    config = active_component('D14.receipt_verification_source_ref', f.case)
    source = reference_values(config)[0]
    verify, verifier = cash.authority_facts(f.actor, f.case, 'D14.recorder_authority_ref', FINANCE, 'finance.cash.verify')
    _, assigner = cash.authority_facts(f.actor, f.case, 'D14.allocation_rule_ref', FINANCE, 'finance.cash.assign')
    allocate, allocator = cash.authority_facts(f.actor, f.case, 'D14.allocation_rule_ref', FINANCE, 'finance.cash.allocate')
    if (source['source'] != RECEIPT_SOURCE or source['currency'] != issue.invoice.currency
            or source['amount_basis'] != issue.invoice.amount_basis or source['require_independent_evidence']
            or not verify['allow_reporter_verify'] or not allocate['allow_verifier_allocation']):
        raise Unavailable('This project requires a separate source, verification or allocation. '
                          'Cancel this step and say “Record a payment” to start the separate bank process.')
    return [config.pk, verifier, assigner, allocator]


def _amount(text):
    value = text.strip()
    if not re.fullmatch(r'(?:\d{1,24}|\d{1,3}(?:,\d{3}){1,7})(?:\.\d{1,2})?', value):
        raise ValueError
    amount = Decimal(value.replace(',', ''))
    if amount <= 0:
        raise ValueError
    return format(amount, 'f')


def _payment(f, issue):
    status = invoice_state.of_invoice(issue.invoice)
    owed = status['owed']
    if status['code'] == 'voided':
        raise Unavailable('This invoice was voided. Choose its replacement for the payment.')
    if owed is None or corrections.unresolved(issue):
        raise Unavailable('Finance needs to reconcile this invoice before applying any more cash.')
    if owed <= 0:
        return receipt(f, issue, 'This invoice has no balance left to pay.', 'Paid', ['Check invoice status'])
    policy = _payment_authority(f, issue)
    currency = issue.invoice.currency
    balance = money(currency, owed)
    f.facts.append(('Outstanding', balance))
    amount = f.field('amount', 'Amount received', f'How much reached the bank? The balance is {balance}. '
                     'Enter a positive number with at most two decimal places.', parse=_amount)
    if Decimal(amount) > owed:
        f.clear('amount')
        f.ask('amount', f'That exceeds the outstanding balance of {balance}. I haven’t recorded any cash. '
              'Check the reference and amount. If this is an overpayment, cancel for Finance review.')
    day = f.field('received_at', 'Received', 'When did the money arrive? Give today or an earlier date.',
                  parse=_day, suggestions=['Today', 'Yesterday'])
    how = f.field('how', 'Method', 'How was it paid?', max_len=100, suggestions=['Bank transfer', 'Cheque'])
    ref = f.field('transaction_ref', 'Bank reference', 'What is the exact bank transaction reference?', max_len=100)
    upload = None
    if f.state.get('attachments'):
        upload = f.uploaded('proof', 'Proof', ('.pdf',), 'Attach the payment proof as a private PDF.')
    else:
        if not f.values.get('no_proof') and normal(f.input('proof')) not in SKIP:
            f.ask('proof', 'Attach a private PDF as proof, or say “skip” to record this payment without an attachment.',
                  upload=True, suggestions=['Skip'])
        f.remember('no_proof', True, 'Proof', 'No attachment')
    f.facts.append(('Balance after payment', money(currency, owed - Decimal(amount))))
    confirm(f, issue, 'Confirm invoice payment',
            'Confirm only if you verified the payment. I’ll record and verify this receipt under your name, '
            'assign it to the signed agreement and apply it to this invoice.',
            durable=upload is not None, policy=policy, balance=str(owed))
    try:
        result = payment_records.record(f.actor, f.case.pk, issue.pk, amount, date.fromisoformat(day),
                                        how, ref, file_for(upload) if upload else None)
    except ValidationError as exc:
        raise Unavailable('Finance didn’t record a new payment. Check for an existing bank reference, '
                          'a changed balance or a verification requirement before retrying.') from exc
    suggestions = ['Check invoice status', 'Show billing stages']
    if result['owed'] > 0 and can(f.actor, f.case, 'finance.short_payment.read'):
        suggestions.insert(1, 'Check short payment')
    return receipt(f, issue, f'I applied {money(currency, amount)} to {issue.number.number}. '
                   f'The remaining balance is {money(currency, result["owed"])}.',
                   'Paid' if result['owed'] == 0 else 'Part paid', suggestions,
                   [metric('Total paid', money(currency, result['paid'])), metric('Balance', money(currency, result['owed']))],
                   receipt_id=result['receipt'].pk)


def apply(f, issue, delivery):
    if f.state['action'] in ('manual', 'payment') and 'method' in f.raw:
        f.clear('how')
        f.raw['how'] = f.raw.pop('method')
    if f.state['action'] == 'manual':
        return _manual(f, issue, delivery)
    if f.state['action'] == 'settle':
        return _settle(f, issue, delivery)
    if f.state['action'] == 'payment':
        return _payment(f, issue)
    from . import chat_line_billing_corrections

    return chat_line_billing_corrections.apply(f, issue)
