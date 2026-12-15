"""Finance records a client's payment against an issued invoice (PSL's invoice rules, design engineer, 14 Dec 2026, rule 4).

The person recording gives the amount received, the date, how it was paid and the bank reference, may attach proof, and
picks the invoice it pays. Part payment is allowed and leaves the balance shown. The receipt source is "Recorded by
Finance" (D14.receipt_verification_source_ref, source `recorded-by-finance`); QuickBooks will be a second source when its
connection is live. One call runs the existing cash services in order, unchanged (report, verify, assign to the signed
record, allocate to the invoice), as the person recording, in the Finance role the rule names (D14.recorder_authority_ref,
D14.allocation_rule_ref), so every permission, role and database check still applies. A payment above what the invoice
still owes is refused: PSL to confirm what happens to an overpayment. The same payment (invoice, date and bank reference)
recorded twice is refused by the receipt's unique reference.
"""
import hashlib
import json
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.models import Case
from apps.core.services import add_evidence, lock_case
from apps.identity.services import require

from . import cash, corrections, signed_billing
from .invoice_numbers import of_issue
from .models import InvoiceIssue
from .psl_invoice_rules import FINANCE, RECEIPT_SOURCE

OVERPAID = 'This is more than the invoice still owes. PSL to confirm what happens to an overpayment; record up to the balance.'


def _amount(value):
    try:
        amount = Decimal(str(value).replace(',', '').strip())
    except (InvalidOperation, ValueError):
        raise ValidationError('Enter the amount received, e.g. 2500000.00.') from None
    if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal('0.01')):
        raise ValidationError('Enter the amount received in naira and kobo (at most two decimal places).')
    return amount


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValidationError(f'Enter {label} (at most {limit} characters).')
    return value.strip()


def _received_at(day):
    if day > timezone.localdate():
        raise ValidationError('The payment date cannot be in the future.')
    noon = timezone.make_aware(datetime.combine(day, time(12)))
    return min(noon, timezone.now() - timedelta(seconds=1))


def _rev(case):
    return Case.objects.get(pk=case.pk).revision


@transaction.atomic
def record(actor, case_id, issue_id, amount, received_on, how, bank_reference, proof=None):
    """Record one payment to one issued invoice; returns {'receipt', 'paid', 'owed'} with the balance left."""
    case = lock_case(actor, case_id, 'finance.cash.record')
    require(actor, case, 'finance.read')
    issue = InvoiceIssue.objects.select_related('invoice__preparation__coverage').filter(pk=issue_id, invoice__case=case).first()
    if issue is None:
        raise ValidationError('Choose the issued invoice this payment is for.')
    if issue.invoice.preparation.kind != signed_billing.KIND:
        raise ValidationError('This invoice is not for a signed SOW, so a payment cannot be recorded against it. Payments are recorded only on invoices raised from a signed SOW.')
    amount = _amount(amount)
    how = _text(how, 'how it was paid', 100)
    bank_reference = _text(bank_reference, 'the bank reference', 100)
    if corrections.state(issue)['voided']:
        raise ValidationError('This invoice was voided by a correction; record the payment against its replacement.')
    owed = cash.open_amount(issue)
    if amount > owed:
        raise ValidationError(OVERPAID)
    invoice, coverage = issue.invoice, issue.invoice.preparation.coverage
    number = of_issue(issue)
    shown = number.number if number else invoice.reference
    digest = hashlib.sha256(bank_reference.casefold().encode()).hexdigest()[:12]
    value = {'source': RECEIPT_SOURCE, 'transaction_ref': f'{shown}.{received_on:%Y%m%d}.{digest}', 'customer': coverage.customer,
             'amount': format(amount, 'f'), 'currency': invoice.currency, 'amount_basis': invoice.amount_basis,
             'received_at': _received_at(received_on).isoformat()}
    upload = None
    if proof is not None:
        from apps.agents.upload_views import upload_file
        upload = upload_file(actor, case, proof)
    source = f'psl:payment-recorded-by-finance:{issue.pk}'
    statement = json.dumps(value)
    receipt = cash.report(actor, case.pk, add_evidence(actor, case.pk, 'cash_report', statement, source).pk, _rev(case))
    lot = cash.verify(actor, case.pk, receipt.pk, FINANCE,
                      add_evidence(actor, case.pk, 'cash_verification', statement, source).pk, _rev(case))
    detail = (f'Payment recorded by Finance for invoice {shown}: {format(amount, "f")} {invoice.currency} received on '
              f'{received_on:%d %b %Y}, paid by {how}, bank reference {bank_reference}.'
              + (f' Proof: {upload.name} (sha256 {upload.sha256}).' if upload else ' No proof attached.'))
    cash.assign(actor, case.pk, receipt.pk, coverage.pk, FINANCE,
                add_evidence(actor, case.pk, 'cash_correction', detail, source).pk, detail[:2000], _rev(case))
    cash.allocate(actor, case.pk, lot.pk, issue.pk, format(amount, 'f'), f'payment:{receipt.pk}', FINANCE,
                  add_evidence(actor, case.pk, 'cash_allocation', detail, source).pk, _rev(case))
    left = cash.open_amount(issue)
    return {'receipt': receipt, 'paid': cash.sum_amount(cash.allocations(issue=issue)), 'owed': left, 'proof': upload}
