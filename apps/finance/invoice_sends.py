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

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import event, lock_case
from apps.identity.services import require

from adapters import invoice_email, invoice_pdf

from . import corrections, signed_billing
from .invoice_numbers import of_issue
from .models import InvoiceIssue, InvoiceSend

ACTION = 'finance.invoice.deliver'
HOW = {key for key, _ in InvoiceSend.HOW}
_UNSET = object()


def _issue(case, issue_id):
    issue = InvoiceIssue.objects.select_related('invoice__preparation__coverage', 'invoice__case').filter(
        pk=issue_id, invoice__case=case).first()
    if issue is None or of_issue(issue) is None or issue.invoice.preparation.kind != signed_billing.KIND:
        raise ValidationError('Choose an issued invoice of a signed SOW stage on this project.')
    if corrections.state(issue)['voided']:
        raise ValidationError('This invoice was voided by a correction; send its replacement instead.')
    return issue


def document(issue):
    """What the PDF shows."""
    from apps.pmo.sow_document import ORGANISATION, money, office_address

    invoice = issue.invoice
    value, stage = signed_billing.stage_invoice(invoice)
    number = of_issue(issue)
    due = signed_billing.due(invoice, issue)
    day = lambda d: f'{d.day} {d:%B %Y}' if d else None
    return {'organisation': ORGANISATION, 'office': office_address(invoice.case), 'number': number.number,
            'replaces': number.replaces.number if number.replaces_id else None,
            'issued_on': day(timezone.localdate(issue.created_at)), 'due_on': day(due),
            'client': value['client'] if value else invoice.preparation.coverage.customer,
            'project': value['project'] if value else invoice.case.title, 'contract': invoice.preparation.coverage.contract,
            'description': f'{stage["name"]} ({stage["percent"]}% of the signed contract)' if stage else invoice.reference,
            'amount': money(invoice.currency, invoice.amount)}


def sent_before(issue):
    return InvoiceSend.objects.filter(issue=issue, status='sent').exists()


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
def _reserve(actor, case_id, issue_id, values, *, operation_key=None, expected=None,
             expected_contact=None, expected_copy=None, expected_last_send=_UNSET):
    case = lock_case(actor, case_id, ACTION, expected)
    require(actor, case, 'case.read')
    require(actor, case, 'finance.read')
    issue = _issue(case, issue_id)
    if operation_key is not None:
        if not isinstance(operation_key, uuid.UUID) or InvoiceSend.objects.filter(operation_key=operation_key).exists():
            raise ValidationError('This send request was already recorded. Check the original delivery record.')
        if expected is None or expected_contact is None or type(expected_copy) is not bool or expected_last_send is _UNSET:
            raise ValidationError('Review the current invoice, copy status and client contact before sending.')
    if values['kind'] == 'email' and InvoiceSend.objects.filter(issue=issue, kind='email', status__in=['pending', 'unknown']).exists():
        raise ValidationError('An earlier email of this invoice is not settled yet. Check the mailbox and settle it before sending again.')
    copy = sent_before(issue)
    if values['kind'] == 'email':
        # Resolve the signed contact only after acquiring the same project lock as the reservation.
        found = contact(issue)
        if found is None:
            raise ValidationError('The signed SOW has no client email to send to. Add the client’s billing contact email, or '
                                  'download the PDF and record how you sent it.')
        if (expected_contact is not None and tuple(expected_contact) != found or
                expected_copy is not None and expected_copy is not copy or
                expected_last_send is not _UNSET and expected_last_send !=
                InvoiceSend.objects.filter(issue=issue).order_by('-pk').values_list('pk', flat=True).first()):
            raise ValidationError('The client contact or send history changed. Review this invoice again before sending.')
        if not invoice_email.configured():
            raise ValidationError(invoice_email.NOT_SET_UP)
        name, address = found
        values = dict(values, sent_to=name[:160], address=address)
    data = invoice_pdf.render(document(issue), copy=copy)
    row = InvoiceSend.objects.create(case=case, issue=issue, copy=copy, pdf_sha256=hashlib.sha256(data).hexdigest(),
                                     operation_key=operation_key or uuid.uuid4(), actor=actor, **values)
    event(actor, case, 'invoice.send_' + ('reserved' if values['kind'] == 'email' else 'recorded'), send=row.pk, issue=issue.pk,
          kind=row.kind, how=row.how, copy=copy, pdf_sha256=row.pdf_sha256)
    return row, data


def _finish(row, status, receipt='', error=''):
    with transaction.atomic():
        row = InvoiceSend.objects.select_for_update().get(pk=row.pk)
        row.status, row.receipt, row.error = status, receipt[:200], error[:300]
        row.save(update_fields=['status', 'receipt', 'error'])
        event(row.actor, row.case, 'invoice.send_' + status, send=row.pk, issue=row.issue_id)
    return row


def send_email(actor, case_id, issue_id, *, operation_key=None, expected=None, expected_contact=None,
               expected_copy=None, expected_last_send=_UNSET):
    """(a) Email the invoice with its PDF to the client contact on the signed SOW. Runs outside any open transaction."""
    if connection.in_atomic_block:
        raise ValidationError('Sending an email needs its own transaction boundary.')
    row, data = _reserve(actor, case_id, issue_id,
                         {'kind': 'email', 'how': 'email', 'sent_on': timezone.localdate(), 'status': 'pending'},
                         operation_key=operation_key, expected=expected, expected_contact=expected_contact,
                         expected_copy=expected_copy, expected_last_send=expected_last_send)
    issue, name, address = row.issue, row.sent_to, row.address
    number = of_issue(issue).number
    message_id = f'<{row.operation_key}@invoices.psl-factory>'
    body = (f'Dear {name},\n\nPlease find attached invoice {number}'
            + (' (a copy of the invoice sent earlier)' if row.copy else '')
            + f' from {document(issue)["organisation"]}.\n\nThank you.\n')
    try:
        receipt = invoice_email.send(address, f'Invoice {number}' + (' (copy)' if row.copy else ''), body,
                                     f'{number}{"-copy" if row.copy else ""}.pdf', data, message_id)
    except invoice_email.NotSent as exc:
        return _finish(row, 'failed', error=' '.join(exc.messages))
    except Exception as exc:  # the mail server may have taken it: not known until Finance checks
        return _finish(row, 'unknown', error=f'The mail server did not confirm the send ({type(exc).__name__}). Check the mailbox, then settle it.')
    return _finish(row, 'sent', receipt=receipt)


def record_sent(actor, case_id, issue_id, how, sent_to, sent_on, address=''):
    """(b) Finance downloaded the PDF and sent it by hand: how, to whom and when."""
    if how not in HOW:
        raise ValidationError('Choose how the invoice was sent.')
    if not isinstance(sent_to, str) or not sent_to.strip() or len(sent_to) > 160:
        raise ValidationError('Say who the invoice was sent to.')
    if sent_on > timezone.localdate():
        raise ValidationError('The send date cannot be in the future.')
    row, _ = _reserve(actor, case_id, issue_id, {'kind': 'recorded', 'how': how, 'sent_to': sent_to.strip(),
                                                 'address': (address or '').strip()[:300], 'sent_on': sent_on, 'status': 'sent'})
    return row


@transaction.atomic
def settle(actor, case_id, send_id, sent, note):
    """Finance settles an email whose outcome was not known, after checking the mailbox."""
    case = lock_case(actor, case_id, ACTION)
    row = InvoiceSend.objects.select_for_update().filter(pk=send_id, case=case, kind='email', status='unknown').first()
    if row is None:
        raise ValidationError('Choose an email of this project whose outcome is not known.')
    if not isinstance(note, str) or not note.strip() or len(note) > 300:
        raise ValidationError('Say what you found in the mailbox (at most 300 characters).')
    row.status, row.error = ('sent' if sent else 'failed'), note.strip()
    row.save(update_fields=['status', 'error'])
    event(actor, case, 'invoice.send_settled', send=row.pk, status=row.status, note=row.error)
    return row
