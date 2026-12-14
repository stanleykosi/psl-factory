"""Correcting an issued invoice (PSL's invoice rules, design engineer, 14 Dec 2026, rule 3).

A correction is a new invoice with a new number that names the one it replaces; the original stays in history as Voided.
Here that is the existing correction machinery, unchanged: Finance asks for the correction, which records a void note for
the invoice's whole amount (apps/finance/corrections.capture); the Finance Lead approves it as the matrix's
`invoice_correction` reviewer (apps/finance/financial_reviews.review); the void is applied through the reserved effect
(`void`). Then Finance prepares the replacement for the same signed stage, naming the voided issue, and it follows the
ordinary invoice path: the Finance Lead's approval, then issue (which gives it the next PSL-INV number naming the one it
replaces) and delivery to the internal register. A paid or part-paid invoice is not voided: the rule holds it until
payments are reversed (PSL to confirm how).
"""
import json

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core.services import add_evidence, lock_case
from apps.identity.services import require

from . import corrections, invoice_delivery, invoices, signed_billing
from .invoice_identity import bind_stage
from .invoice_numbers import of_issue
from .models import InvoiceIssue
from .psl_invoice_rules import FINANCE


def _issue(case, issue_id):
    issue = InvoiceIssue.objects.select_related('invoice__preparation').filter(pk=issue_id, invoice__case=case).first()
    if issue is None or issue.invoice.preparation.kind != signed_billing.KIND:
        raise ValidationError('Choose an issued invoice of a signed SOW stage on this project.')
    return issue


def replaceable(case, coverage, position, issue_id):
    """The issued invoice a replacement names: of this record and stage, and voided."""
    issue = _issue(case, issue_id)
    snapshot = issue.invoice.preparation.snapshot
    if issue.invoice.preparation.coverage_id != coverage.pk or snapshot['stage'] != position:
        raise ValidationError('The replacement must be for the same billing stage as the invoice it replaces.')
    if not corrections.state(issue)['voided']:
        raise ValidationError('Void the issued invoice before preparing its replacement.')
    return issue


@transaction.atomic
def request_void(actor, case_id, issue_id, reason, expected):
    """Finance asks to correct an issued invoice: a void note for its whole amount, naming its number."""
    case = lock_case(actor, case_id, 'finance.invoice.correction.draft', expected)
    issue = _issue(case, issue_id)
    number = of_issue(issue)
    invoice = issue.invoice
    note = {'document_ref': f'{number.number if number else invoice.reference}-VOID', 'invoice_reference': invoice.reference,
            'kind': 'void', 'amount': None, 'currency': invoice.currency, 'amount_basis': invoice.amount_basis}
    proof = add_evidence(actor, case.pk, 'invoice_void_note', json.dumps(note), f'psl:invoice-void:{issue.pk}')
    case.refresh_from_db(fields=['revision'])
    return corrections.capture(actor, case.pk, issue.pk, proof.pk, None, reason, case.revision)


def void(actor, case_id, correction_id, expected):
    """Apply an approved void (the reserved correction effect, through the internal register)."""
    job = corrections.reserve(actor, case_id, correction_id, 'adjust', FINANCE, expected)
    invoice_delivery.run_once(case_id=case_id, job_id=job.pk)
    job.refresh_from_db()
    if job.status != 'confirmed':
        raise ValidationError(job.error or 'The void is not confirmed yet; check it before trying again.')
    return job


@transaction.atomic
def prepare_replacement(actor, case_id, issue_id, reference, expected):
    """The replacement draft for the voided invoice's stage, naming it; its identity is declared with the draft."""
    case = lock_case(actor, case_id, 'finance.invoice.draft', expected)
    require(actor, case, 'finance.billing.prepare')
    issue = _issue(case, issue_id)
    prep = issue.invoice.preparation
    row = signed_billing.prepare(actor, case.pk, prep.coverage_id, prep.snapshot['stage'], prep.handoff_id, case.revision,
                                 replaces=issue.pk)
    if row.result['status'] != 'prepared':
        raise ValidationError('; '.join(row.result['findings']))
    case.refresh_from_db(fields=['revision'])
    from datetime import date

    invoice = invoices.draft(actor, case.pk, row.pk, reference, date.fromisoformat(row.result['due_date']), case.revision)
    bind_stage(actor, invoice)
    return invoice


def issue(actor, case_id, invoice_id):
    """Issue an approved replacement and deliver it to the internal register (outside any open transaction)."""
    from apps.core.models import Case

    for kind in ('issue', 'deliver'):
        case = Case.objects.get(pk=case_id)
        job = invoices.reserve(actor, case_id, invoice_id, kind, FINANCE, case.revision)
        invoice_delivery.run_once(case_id=case_id, job_id=job.pk)
        job.refresh_from_db()
        if job.status != 'confirmed':
            raise ValidationError(job.error or 'The invoice is not confirmed yet; check it before trying again.')
    return InvoiceIssue.objects.get(invoice_id=invoice_id)
