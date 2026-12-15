"""Signed-stage voids and replacements. A request, review and effect are separate turns."""
from django.core.exceptions import ValidationError
from django.utils import timezone

from adapters.billing_usage import KEY
from apps.core.services import add_evidence
from apps.finance import corrections, financial_reviews, invoice_replacements, invoices, signed_billing
from apps.finance.analysis import review_authority
from apps.finance.models import (
    FinancialCorrectionReview, Invoice, InvoiceCorrection, InvoiceCorrectionAcceptance,
    InvoiceDelivery, InvoiceJob, InvoiceNumber, InvoiceReview,
)
from apps.finance.psl_invoice_rules import FINANCE

from .chat_line_billing import money, receipt
from .chat_line_billing_effects import confirm
from .chat_line_tools import Unavailable, display, say_day


def _review(f, issue, record, *, correction):
    """The reviewer supplies both the decision and the grounds. The native matrix decides who may review."""
    verb, kind = f.state['action'].split('_')
    purpose = 'invoice_correction' if correction else 'invoice'
    authority = review_authority(f.actor, f.case, purpose, FINANCE, verb, record.actor_id,
                                 invoice=None if correction else record)
    if correction:
        packet = corrections.review_snapshot(record)
        evidence_kind = 'financial_correction_review'
    else:
        invoices.current(record)
        packet = invoices.review_packet(record)
        evidence_kind = 'invoice_review'
    proof = f.field('note', 'Review evidence', f'What did you personally check for this {kind}? '
                    'Give the supporting record or finding.')
    why = f.field('reason', 'Decision reason', f'Why do you want to {verb} this {kind}?')
    decision = {'approve': 'approval', 'reject': 'rejection', 'return': 'return'}[verb]
    confirm(f, issue, f'Confirm {kind} {decision}', f'I’ll record your decision to {verb} this {kind}. '
            'This step does not void, issue or send an invoice.', packet=packet, authority=authority, record=record.pk)
    evidence = add_evidence(f.actor, f.case.pk, evidence_kind, proof, f'psl:assistant:billing:{f.key}', f.case.revision)
    f.case.refresh_from_db(fields=['revision'])
    if correction:
        review = financial_reviews.review(f.actor, f.case.pk, 'invoice', record.pk, FINANCE, verb,
                                          evidence.pk, why, f.case.revision)
    else:
        review = invoices.review(f.actor, f.case.pk, record.pk, FINANCE, verb, evidence.pk, why, f.case.revision)
    status = {'approve': 'Approved', 'reject': 'Rejected', 'return': 'Returned'}[review.verdict]
    next_step = 'Apply approved void' if correction else 'Issue replacement invoice'
    return receipt(f, issue, f'{status} · {record.reference} v{record.version}\nYour decision and evidence are recorded.',
                   status, [next_step] if review.verdict == 'approve' else ['Show billing stages'], review_id=review.pk)


def _correction(f, issue, state):
    if state['voided']:
        return receipt(f, issue, f'{issue.number.number} is already voided.', 'Voided', ['Show billing stages'])
    if state['allocations']:
        raise Unavailable('This invoice has payments against it. Finance must reconcile those allocations first. '
                          'I haven’t reversed any payment or changed the invoice.')
    if corrections.unresolved(issue):
        raise Unavailable('Another correction was reserved or has an uncertain result. Reconcile that job before continuing.')
    if issue.sends.filter(kind='email', status__in=['pending', 'unknown']).exists():
        return receipt(f, issue, 'Resolve the previous email outcome before changing this invoice.',
                       'Check the mailbox', ['Reconcile invoice email'])
    action = f.state['action']
    row = InvoiceCorrection.objects.filter(case=f.case, issue=issue, kind='void').order_by('-pk').first()
    f.facts.append(('Full amount to void', money(issue.invoice.currency, state['face'])))
    if action == 'correction':
        if row and row.payload['base_state'] == state:
            review = FinancialCorrectionReview.objects.filter(correction=row).order_by('-pk').first()
            if not review or review.verdict == 'approve':
                return receipt(f, issue, f'A void request already exists for {issue.number.number}. '
                               'I haven’t created another one.', 'Approved' if review else 'Awaiting review',
                               ['Apply approved void'] if review else ['Check invoice status'])
        reason = f.field('reason', 'Reason', 'What needs correcting on this invoice?')
        confirm(f, issue, 'Confirm void request',
                'I’ll request a full void for Finance review. The original stays in force until the approved void is applied.',
                base=state)
        request = invoice_replacements.request_void(f.actor, f.case.pk, issue.pk, reason, f.case.revision)
        return receipt(f, issue, f'I recorded {request.reference} for Finance review. '
                       f'{issue.number.number} remains in force.', 'Awaiting review', ['Check invoice status'],
                       correction_id=request.pk)
    if not row:
        raise Unavailable('There is no full void request for this invoice. Request an invoice correction first.')
    f.facts.extend([('Void note', f'{row.reference} v{row.version}'), ('Request reason', display(row.reason))])
    if action != 'void':
        return _review(f, issue, row, correction=True)
    try:
        _, intent, previous = corrections.guard_reserve(f.actor, f.case, row.pk, 'adjust', FINANCE)
    except ValidationError as exc:
        raise Unavailable('The current void needs verified Finance approval and matching invoice evidence.') from exc
    if previous or intent['adapter']['implementation'] != 'internal_invoice_register_v1':
        raise Unavailable('Check the original correction in the invoice register before taking further action.')
    confirm(f, issue, 'Confirm approved void',
            'I’ll apply the approved full void in the internal register. The original invoice stays in history.',
            intent=intent)
    job = invoice_replacements.void(f.actor, f.case.pk, row.pk, f.case.revision)
    if not InvoiceCorrectionAcceptance.objects.filter(correction=row, job=job).exists():
        raise ValidationError('Void acceptance missing')
    return receipt(f, issue, f'{issue.number.number} is voided. It remains in history. '
                   'You can now prepare a replacement for the same billing stage.', 'Voided',
                   ['Prepare replacement invoice', 'Show billing stages'], correction_id=row.pk)


def _reference(value):
    if not KEY.fullmatch(value):
        raise ValueError
    return value


def _prepare(f, issue, prior):
    if prior:
        review = InvoiceReview.objects.filter(invoice=prior).order_by('-pk').first()
        if not review or review.verdict == 'approve':
            return receipt(f, issue, f'A replacement draft already exists · {prior.reference} v{prior.version}. '
                           'Check its review before creating another draft.', 'Draft on file',
                           ['Issue replacement invoice'] if review else ['Show billing stages'])
    prep = issue.invoice.preparation
    terms, stage = signed_billing.stage_invoice(issue.invoice)
    if not stage:
        raise Unavailable('I couldn’t verify the original signed billing stage. Check the signed agreement first.')
    # The same preparation calculation supplies the amount and due date shown to the person.
    preview = signed_billing._snapshot(prep.coverage, terms, prep.snapshot['stage'], prep.handoff,
                                       timezone.localdate(), replaces=issue.pk)
    result = signed_billing._result(prep.coverage, terms, preview)
    if result['status'] != 'prepared':
        raise Unavailable('The original stage is missing current terms or a milestone handoff. Check project billing.')
    reference = f.field('reference', 'Draft reference', 'Give a new internal draft reference, such as INV-STAGE-R1. '
                        'The register assigns a new client number only on issue.', max_len=100, parse=_reference)
    f.facts.extend([('Stage', stage['name']), ('Replacement', money(result['currency'], result['total'])),
                    ('Due', result['due_date'])])
    confirm(f, issue, 'Confirm replacement draft', 'I’ll prepare the replacement for Finance review. '
            'This does not issue an invoice or email the client.', preview=preview, result=result)
    draft = invoice_replacements.prepare_replacement(f.actor, f.case.pk, issue.pk, reference, f.case.revision)
    if draft.preparation.snapshot != preview or draft.preparation.result != result:
        raise ValidationError('Replacement preparation changed')
    return receipt(f, issue, f'I prepared {draft.reference} to replace {issue.number.number}. '
                   'The new draft needs Finance review before issue.', 'Awaiting review', ['Show billing stages'],
                   draft_id=draft.pk)


def _replacement(f, issue, state):
    if not state['voided']:
        raise Unavailable('The original invoice is still in force. Request and apply an approved full void first.')
    existing = InvoiceNumber.objects.filter(replaces=issue.number, issue__invoice__case=f.case).select_related('issue').first()
    if existing:
        return receipt(f, issue, f'{issue.number.number} was already replaced by {existing.number}.',
                       'Issued', [f'Check invoice {existing.number}'])
    draft = Invoice.objects.filter(case=f.case, preparation__kind=signed_billing.KIND,
                                   preparation__coverage_id=issue.invoice.preparation.coverage_id,
                                   preparation__snapshot__replaces=issue.pk).select_related('preparation').order_by('-pk').first()
    if draft and InvoiceJob.objects.filter(invoice__case=f.case, invoice__obligation_key=draft.obligation_key,
                                          status__in=['pending', 'leased', 'held', 'unknown']).exists():
        raise Unavailable('An earlier replacement has unresolved work. Check its original register entry before retrying.')
    if f.state['action'] == 'replacement':
        return _prepare(f, issue, draft)
    if not draft:
        raise Unavailable('I couldn’t find the replacement draft for this voided invoice. Prepare one first.')
    invoice_replacements.replaceable(f.case, draft.preparation.coverage, draft.preparation.snapshot['stage'], issue.pk)
    f.facts.extend([('Replaces', issue.number.number), ('Draft', f'{draft.reference} v{draft.version}'),
                    ('Replacement amount', money(draft.currency, draft.amount)), ('Due', say_day(draft.due_date))])
    if f.state['action'] != 'issue':
        return _review(f, issue, draft, correction=False)
    try:
        _, intent, prior = invoices.guard_reserve(f.actor, f.case, draft.pk, 'issue', FINANCE)
    except ValidationError as exc:
        raise Unavailable('Issue needs a current approved replacement, its signed stage and verified source evidence.') from exc
    if prior or intent['adapter']['implementation'] != 'internal_invoice_register_v1':
        raise Unavailable('Check the previous invoice operation and its register entry before continuing.')
    confirm(f, issue, 'Confirm replacement issue', 'I’ll issue the approved replacement with a new number and '
            'deliver it to the internal register. I won’t email the client.', intent=intent)
    # The exact internal register adapter participates in the project transaction.
    # invoice_delivery.run_once rejects external adapters inside this boundary.
    replacement = invoice_replacements.issue(f.actor, f.case.pk, draft.pk)
    if (replacement.number.replaces_id != issue.number.pk
            or not InvoiceDelivery.objects.filter(invoice=draft, job__status='confirmed').exists()):
        raise ValidationError('Replacement receipt missing')
    return receipt(f, replacement, f'{replacement.number.number} was issued in the internal register. '
                   f'It replaces {issue.number.number}. No client email was sent.', 'Issued',
                   ['Download invoice PDF', 'Email this invoice', 'Check invoice status'])


def apply(f, issue):
    action = f.state['action']
    state = corrections.state(issue)
    if action in ('void', 'correction') or action.endswith('_correction'):
        return _correction(f, issue, state)
    return _replacement(f, issue, state)
