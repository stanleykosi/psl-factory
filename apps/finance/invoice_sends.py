"""Sending an issued invoice to the client (PSL's invoice rules, design engineer, 14 Dec 2026, rule 2).

Two ways, both recorded as an InvoiceSend: (a) from PSL Factory by email straight to the client contact on the signed SOW
with the PDF attached, or (b) Finance downloads the PDF, sends it by hand and records how, to whom and when. Sending the
same invoice again is a copy of that invoice (the PDF says COPY), never a new invoice or number.

The client contact on the signed SOW is the address the signed SOW version was sent to by email (the PM's send record),
else the client's billing contact for the record's customer. An email whose outcome is not known (the mail server did not
answer) stays "Not known yet" and blocks another email until Finance checks the mailbox and settles it: an uncertain
effect is reconciled before it is retried.
"""
import hashlib
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation, localcontext

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import event, lock_case
from apps.documents.contracts import digest
from apps.identity.services import require

from adapters import invoice_email, invoice_pdf

from . import corrections, signed_billing
from .invoice_numbers import of_issue
from .models import InvoiceIssue, InvoiceSend

ACTION = 'finance.invoice.deliver'
HOW = {key for key, _ in InvoiceSend.HOW}


def amounts(invoice):
    """Never derive tax from an example document. Use the reviewed invoice lines."""
    unavailable = dict(basis='unitemised', net=None, tax=None)
    if invoice.preparation.kind == signed_billing.KIND:
        return dict(basis='not_applied', net=format(invoice.amount, 'f'), tax=None)
    lines = invoice.payload.get('lines')
    if not lines or invoice.preparation.kind != 'usage':
        return unavailable
    try:
        with localcontext() as ctx:
            ctx.prec = 512
            net = tax = Decimal(0)
            for line in lines:
                if not line['period'] or not line['unit']:
                    return unavailable
                if not all(n.is_finite() and n >= 0 for n in (Decimal(line['quantity']), Decimal(line['rate']))):
                    return unavailable
                fee, charge, total = (Decimal(line[k]) for k in ('net','tax','total'))
                if not all(n.is_finite() and n >= 0 for n in (fee,charge,total)) or fee + charge != total:
                    return unavailable
                net += fee
                tax += charge
            if net + tax == invoice.amount:
                return dict(basis='itemised',net=format(net,'f'),tax=format(tax,'f'))
    except (InvalidOperation,TypeError,KeyError,ValueError):
        pass
    return unavailable


def _issue(case, issue_id):
    issue = InvoiceIssue.objects.select_related('invoice__preparation__coverage', 'invoice__case').filter(
        pk=issue_id, invoice__case=case).first()
    if issue is None or of_issue(issue) is None:
        raise ValidationError('Choose a numbered invoice issued on this project.')
    if amounts(issue.invoice)['basis']=='unitemised':
        raise ValidationError('Check the approved tax breakdown before sending a client copy.')
    if corrections.state(issue)['voided']:
        raise ValidationError('This invoice was voided by a correction; send its replacement instead.')
    if corrections.unresolved(issue):
        raise ValidationError('Check the open invoice correction before sending.')
    return issue


def billed_periods(invoice):
    """A year-long service agreement can yield a single month's bill."""
    if invoice.preparation.kind == 'usage':
        return sorted({row['period'] for row in invoice.payload.get('lines') or []
                       if isinstance(row,dict) and isinstance(row.get('period'),str) and row['period']})
    return []


def review_details(invoice):
    from .billing_math import usage_groups
    cover = invoice.preparation.coverage
    value, stage = signed_billing.stage_invoice(invoice)
    breakdown = amounts(invoice)
    return dict(customer=value['client'] if value else cover.customer,
                service=cover.service, contract=cover.contract,
                stage=stage['name'] if stage else None,
                due_date=invoice.due_date, amounts=breakdown,
                charges=usage_groups(invoice.payload['lines']) if breakdown['basis']=='itemised' else [])


def document(issue):
    """What the PDF shows."""
    from apps.pmo.sow_document import ORGANISATION, CURRENCY_SIGNS, office_address
    from .rules import ROUNDING

    invoice = issue.invoice
    value, stage = signed_billing.stage_invoice(invoice)
    number = of_issue(issue)
    due = signed_billing.due(invoice, issue) if invoice.preparation.kind == signed_billing.KIND else invoice.due_date
    review = review_details(invoice)
    breakdown = review['amounts']
    usage = breakdown['basis']=='itemised'
    if breakdown['basis']=='unitemised':
        raise ValidationError('Check the approved invoice breakdown before sending.')
    # Old invoices have no presentation metadata. Their frozen line strings
    # retain the original scale, unlike the database's fixed-scale amount.
    presentation = invoice.payload.get('presentation')
    if presentation is None:
        places = max(2, *(-Decimal(line[k]).as_tuple().exponent
                          for line in invoice.payload['lines'] for k in ('net','tax','total') if k in line))
    else:
        places = presentation.get('decimal_places')
        if presentation.get('rounding') not in ROUNDING:
            raise ValidationError('Check the approved invoice rounding method.')
    if type(places) is not int or not 0 <= places <= 8:
        raise ValidationError('Check the approved invoice precision.')
    if Decimal(invoice.payload['amount']) != invoice.amount or invoice.payload['currency'] != invoice.currency:
        raise ValidationError('Invoice amounts or currencies disagree with the approved document.')

    def exact(value, *, grouped=True):
        amount = Decimal(value)
        text = format(amount, (',' if grouped else '') + f'.{places}f')
        if Decimal(text.replace(',', '')) != amount:
            raise ValidationError('The approved amount cannot be shown exactly at this precision.')
        if not grouped:
            return text
        return CURRENCY_SIGNS.get(invoice.currency,invoice.currency+' ') + text

    for row in review['charges']:
        row['total'] = exact(row['total'],grouped=False)
    day = lambda d: f'{d.day} {d:%B %Y}' if d else None
    return {'organisation': ORGANISATION, 'office': office_address(invoice.case), 'number': number.number,
            'replaces': number.replaces.number if number.replaces_id else None,
            'issued_on': day(timezone.localdate(issue.created_at)), 'due_on': day(due),
            'client': value['client'] if value else invoice.preparation.coverage.customer,
            'project': value['project'] if value else invoice.case.title, 'contract': invoice.preparation.coverage.contract,
            'usage': review['charges'], 'currency': invoice.currency,
            'description': f'{stage["name"]} ({stage["percent"]}% of the signed contract)' if stage else invoice.preparation.coverage.service,
            'net': exact(breakdown['net']) if usage else None,
            'tax': exact(breakdown['tax']) if usage else None,
            'amount': exact(invoice.amount)}


def sent_before(issue):
    return InvoiceSend.objects.filter(issue=issue, status='sent').exists()


def _status(row):
    # If the host died after reserving the email, there will be no exception
    # handler left to mark it uncertain. Never release the reservation on time
    # alone. After the SMTP timeout window allow a human mailbox check.
    if row.status == 'pending':
        window = timedelta(seconds=max(300, 10 * (settings.EMAIL_TIMEOUT or 0)))
        if row.created_at + window <= timezone.now():
            return 'unknown'
    return row.status


def delivery_state(issue):
    """Pin the recipient, exact document, and latest attempt before a human confirms a send."""
    latest = InvoiceSend.objects.filter(issue=issue).order_by('-pk').first()
    pending = InvoiceSend.objects.filter(issue=issue,kind='email',status__in=['pending','unknown']).order_by('-pk').first()
    current = pending or latest
    target = contact(issue)
    copy = sent_before(issue)
    revision = digest([issue.pk, issue.sha256, document(issue), target, copy,
                       [current.pk,_status(current)] if current else None])
    return dict(revision=revision,copy=copy,recipient=target[0] if target else None,
                address=target[1] if target else None,configured=invoice_email.configured(),
                latest=None if not current else dict(id=current.pk,status=_status(current),how=current.how,
                    recipient=current.sent_to,address=current.address,date=current.sent_on,copy=current.copy))


def pdf(actor, case_id, issue_id):
    """(filename, PDF bytes) for Download PDF; a copy once the invoice has been sent."""
    case = Case.objects.get(pk=case_id)
    for action in ('case.read', 'finance.read'):
        require(actor, case, action)
    issue = _issue(case, issue_id)
    copy = sent_before(issue)
    number = of_issue(issue).number
    return f'{number}{"-copy" if copy else ""}.pdf', invoice_pdf.render(document(issue), copy=copy)


def contact(issue):
    """(name, email) of the client contact on the signed SOW, or None."""
    from apps.core.models import ClientContactRevision
    from apps.pmo.commercial_models import ClientResponse
    from apps.pmo.sow_models import SowSentRecord

    value, _ = signed_billing.stage_invoice(issue.invoice)
    response = ClientResponse.objects.filter(pk=value['response']).first() if value else None
    version = response.document_version if response else None
    sent = SowSentRecord.objects.filter(version=version).first() if version else None
    if sent and sent.how == 'email':
        try:
            validate_email(sent.where)
            return sent.sent_to, sent.where
        except ValidationError:
            pass
    billing = ClientContactRevision.objects.filter(case=issue.invoice.case, purpose='billing',
                                                   customer=issue.invoice.preparation.coverage.customer).order_by('-number').first()
    if billing and billing.email:
        return billing.name, billing.email
    return None


@transaction.atomic
def _reserve(actor, case_id, issue_id, values, *, expected=None, operation_key=None, expected_case=None):
    case = lock_case(actor, case_id, ACTION, expected_case)
    require(actor, case, 'case.read')
    require(actor, case, 'finance.read')
    issue = _issue(case, issue_id)
    if values['kind'] == 'recorded' and values['sent_on'] < timezone.localdate(issue.created_at):
        raise ValidationError('The send date cannot be before this invoice was issued.')
    if operation_key is not None:
        if not isinstance(operation_key, uuid.UUID) or InvoiceSend.objects.filter(operation_key=operation_key).exists():
            raise ValidationError('This send request was already recorded. Check the original delivery record.')
        if not expected or expected_case is None:
            raise ValidationError('Review the current invoice, copy status and client contact before sending.')
    # Lock in-progress attempts too. Mail completion changes their status without changing the case.
    list(issue.sends.select_for_update().filter(status__in=['pending', 'unknown']).values_list('pk', flat=True))
    state = delivery_state(issue)
    if expected is not None and state['revision'] != expected:
        raise ValidationError('STALE_VERSION: The invoice, contact or last delivery changed. Review the latest record.')
    if state['latest'] and state['latest']['status'] in ('pending', 'unknown'):
        raise ValidationError('An earlier email of this invoice is not settled yet. Check the mailbox and settle it before sending again.')
    copy = state['copy']
    if values['kind'] == 'email':
        if not state['address']:
            raise ValidationError('The signed SOW has no client email to send to. Add the client’s billing contact email, or '
                                  'download the PDF and record how you sent it.')
        if not state['configured']:
            raise ValidationError(invoice_email.NOT_SET_UP)
        values = dict(values, sent_to=state['recipient'][:160], address=state['address'])
    data = invoice_pdf.render(document(issue), copy=copy)
    row = InvoiceSend.objects.create(case=case, issue=issue, copy=copy, pdf_sha256=hashlib.sha256(data).hexdigest(),
                                     operation_key=operation_key or uuid.uuid4(), actor=actor, **values)
    event(actor, case, 'invoice.send_' + ('reserved' if values['kind'] == 'email' else 'recorded'), send=row.pk, issue=issue.pk,
          kind=row.kind, how=row.how, copy=copy, pdf_sha256=row.pdf_sha256)
    return row, data


def _finish(row, status, receipt='', error=''):
    with transaction.atomic():
        row = InvoiceSend.objects.select_for_update().get(pk=row.pk)
        if row.status != 'pending':
            # A slow answer can race a human reconciliation. Preserve that
            # decision and require a fresh check on conflicting evidence.
            event(row.actor, row.case, 'invoice.late_mail_result', send=row.pk,
                  issue=row.issue_id, recorded=row.status, transport=status)
            if status == 'unknown' or row.status == status:
                return row
            status = 'unknown'
            error = 'The late mail result differs from the recorded check. Verify the original message again.'
        row.status, row.receipt, row.error = status, receipt[:200], error[:300]
        row.save(update_fields=['status', 'receipt', 'error'])
        event(row.actor, row.case, 'invoice.send_' + status, send=row.pk, issue=row.issue_id)
    return row


def message(issue, name, copy):
    """(subject, note, attachment name) of the email: what the invoice page shows before it is sent, and what is sent."""
    number = of_issue(issue).number
    body = (f'Dear {name},\n\nPlease find attached invoice {number}'
            + (' (a copy of the invoice sent earlier)' if copy else '')
            + f' from {document(issue)["organisation"]}.\n\nThank you.\n')
    return f'Invoice {number}' + (' (copy)' if copy else ''), body, f'{number}{"-copy" if copy else ""}.pdf'


def send_email(actor, case_id, issue_id, *, expected=None, operation_key=None, expected_case=None):
    """Email one reviewed PDF outside any enclosing transaction, reserving the recipient under lock."""
    if connection.in_atomic_block:
        raise ValidationError('Sending an email needs its own transaction boundary.')
    row, data = _reserve(actor, case_id, issue_id,
                         {'kind': 'email', 'how': 'email', 'sent_on': timezone.localdate(), 'status': 'pending'},
                         expected=expected, operation_key=operation_key, expected_case=expected_case)
    issue, name, address = row.issue, row.sent_to, row.address
    message_id = f'<{row.operation_key}@invoices.psl-factory>'
    subject, body, filename = message(issue, name, row.copy)
    try:
        receipt = invoice_email.send(address, subject, body, filename, data, message_id)
    except invoice_email.NotSent as exc:
        return _finish(row, 'failed', error=' '.join(exc.messages))
    except Exception as exc:  # the mail server may have taken it: not known until Finance checks
        return _finish(row, 'unknown', error=f'The mail server did not confirm the send ({type(exc).__name__}). Check the mailbox, then settle it.')
    return _finish(row, 'sent', receipt=receipt)


def record_sent(actor, case_id, issue_id, how, sent_to, sent_on, address='', *, expected=None):
    """(b) Finance downloaded the PDF and sent it by hand: how, to whom and when."""
    if how not in HOW:
        raise ValidationError('Choose how the invoice was sent.')
    if not isinstance(sent_to, str) or not sent_to.strip() or len(sent_to) > 160:
        raise ValidationError('Say who the invoice was sent to.')
    if sent_on > timezone.localdate():
        raise ValidationError('The send date cannot be in the future.')
    row, _ = _reserve(actor, case_id, issue_id, {'kind': 'recorded', 'how': how, 'sent_to': sent_to.strip(),
                                                 'address': (address or '').strip()[:300], 'sent_on': sent_on, 'status': 'sent'},
                      expected=expected)
    return row


@transaction.atomic
def settle(actor, case_id, send_id, sent, note, *, issue_id=None):
    """Finance settles an email whose outcome was not known, after checking the mailbox."""
    case = lock_case(actor, case_id, ACTION)
    require(actor, case, 'finance.read')
    row = InvoiceSend.objects.select_for_update().filter(pk=send_id, case=case, kind='email').first()
    if row is None or (issue_id is not None and row.issue_id != issue_id) or _status(row) != 'unknown':
        raise ValidationError('Choose an email of this project whose outcome is not known.')
    if type(sent) is not bool:
        raise ValidationError('Confirm whether the original email was sent.')
    if not isinstance(note, str) or not note.strip() or len(note) > 300:
        raise ValidationError('Say what you found in the mailbox (at most 300 characters).')
    row.status, row.error = ('sent' if sent else 'failed'), note.strip()
    row.save(update_fields=['status', 'error'])
    event(actor, case, 'invoice.send_settled', send=row.pk, status=row.status, note=row.error)
    return row
