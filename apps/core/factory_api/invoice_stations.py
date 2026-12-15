"""The invoice line's work page as three stations, Prepare, Send and Paid (F01 · Invoicing boards, design engineer, 14 Dec 2026).

One read (GET /work/{id}/invoice-stations) and the station commands: approve, email the invoice from PSL Factory, download its
PDF, record a send made by hand, record a payment, and correct the invoice (void and replace). Each command calls PSL's invoice
services (apps/finance/invoice_sends, payment_records, invoice_replacements; the factory's own Finance review for approval) as the
person pressing, so every permission, role and database check those services make still applies; the per-record checks here use
the same `require`/`can` the Django pages use. A refusal comes back as one plain sentence.
"""
import re
from datetime import datetime, timedelta
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.core.evidence_access import public_evidence
from apps.core.models import Evidence
from apps.core.services import add_evidence
from apps.finance import invoice_sends, invoice_state, invoice_stations as stations, payment_records, signed_billing
from apps.finance.invoice_numbers import of_issue, of_invoice
from apps.finance.models import InvoiceCorrection, InvoiceReview, InvoiceSend
from apps.identity.services import can, require
from apps.workflows import factory
from apps.workflows.models import FactoryWork, HumanTask

from adapters import invoice_email

from .commands import require_line
from .http import BOOLEAN, DATETIME, ID, REVISION, TEXT, Problem, array, choice, endpoint, nullable, obj
from . import invoice_dispatch
from .invoice_states import RECORD, STAGES, STATE, payload, record, stages as stage_rows
from .work import FINANCE_INVOICE, observed_work

DAY = {'type': 'string', 'format': 'date'}
AMOUNT = nullable({'type': 'string'})
NOTE = {'type': 'string', 'maxLength': 2000}
TAX = 'Tax: not applied'
BANK_DETAILS = 'PSL to confirm'
HOW = [{'value': key, 'label': label} for key, label in InvoiceSend.HOW]
WHY_KEYS = ('client', 'contact', 'stage', 'milestone', 'line', 'amount', 'due', 'number', 'payment_instructions')

PERSON = obj({'name': TEXT, 'role': nullable(TEXT)})
INVOICE = obj({
    'id': ID, 'issue_id': nullable(ID), 'number': nullable(TEXT), 'draft_reference': TEXT, 'replaces': nullable(TEXT), 'project': nullable(TEXT),
    'client': nullable(TEXT), 'contract': nullable(TEXT), 'contract_total': AMOUNT,
    'contact': nullable(obj({'name': TEXT, 'email': nullable(TEXT), 'role': nullable(TEXT)})),
    'stage': nullable(obj({'name': TEXT, 'percent': TEXT, 'on_signing': BOOLEAN, 'position': ID, 'count': ID})),
    'milestone': nullable(obj({'name': TEXT, 'completed_at': DATETIME, 'completed_by': TEXT, 'proof': nullable(TEXT)})),
    'line': TEXT, 'amount': AMOUNT, 'currency': TEXT, 'due_date': nullable(DAY),
    'due_basis': nullable(choice('signing', 'planned_end', 'sent')), 'planned_milestone': nullable(TEXT), 'plan_date': nullable(DAY),
    'tax': TEXT, 'payment_instructions': TEXT, 'drafted_by': TEXT, 'drafted_at': DATETIME, 'pdf_url': nullable(TEXT),
    'why': obj(dict.fromkeys(WHY_KEYS, nullable(TEXT))), 'billing': invoice_dispatch.REVIEW,
}, optional=('billing',))
PREPARE = obj({
    'state': choice('drafting', 'held', 'ready', 'approved', 'issued'), 'doing': nullable(TEXT),
    'held': nullable(obj({'reason': TEXT, 'todo': TEXT, 'mine': BOOLEAN})),
    'can_approve': BOOLEAN, 'approve_reason': nullable(TEXT), 'can_refresh': BOOLEAN, 'replacement': BOOLEAN,
    'approved': nullable(obj({'by': TEXT, 'at': DATETIME})), 'alerted_at': nullable(DATETIME),
})
SEND_ROW = obj({
    'id': ID, 'kind': choice('email', 'recorded'), 'how': TEXT, 'how_label': TEXT, 'sent_to': TEXT, 'address': nullable(TEXT),
    'sent_on': DAY, 'at': DATETIME, 'status': choice('pending', 'sent', 'failed', 'unknown'), 'status_label': TEXT,
    'copy': BOOLEAN, 'by': TEXT, 'note': nullable(TEXT),
})
SEND = obj({
    'email': obj({'set_up': BOOLEAN, 'to': nullable(obj({'name': TEXT, 'email': TEXT})), 'subject': nullable(TEXT),
                  'note': nullable(TEXT), 'attachment': nullable(TEXT)}),
    'can_email': BOOLEAN, 'email_reason': nullable(TEXT), 'can_record': BOOLEAN, 'record_reason': nullable(TEXT),
    'how': array(obj({'value': TEXT, 'label': TEXT}), limit=10), 'sends': array(SEND_ROW, limit=20), 'last_send_id': nullable(ID),
    'delivery_revision': nullable(invoice_dispatch.PIN),
})
PAYMENT = obj({
    'id': ID, 'amount': TEXT, 'currency': TEXT, 'received_on': nullable(DAY), 'how': nullable(TEXT), 'reference': nullable(TEXT),
    'recorded_by': TEXT, 'recorded_at': DATETIME, 'proof': nullable(obj({'name': TEXT, 'url': TEXT})),
})
CORRECTION = obj({
    'can_request': BOOLEAN, 'request_reason': nullable(TEXT), 'can_approve': BOOLEAN, 'voided': BOOLEAN, 'replaced_by': nullable(TEXT),
    'pending': nullable(obj({'reason': TEXT, 'by': TEXT, 'at': DATETIME, 'can_approve': BOOLEAN, 'approve_reason': nullable(TEXT)})),
    'chain': array(obj({'reference': TEXT, 'state': TEXT}), limit=10),
})
PAID = obj({
    'state': nullable(STATE), 'payments': array(PAYMENT, limit=30), 'can_record': BOOLEAN, 'record_reason': nullable(TEXT),
    'alerted': array(PERSON, limit=10), 'alerted_on': nullable(DAY), 'correction': CORRECTION,
})
EVENT = obj({'key': TEXT, 'label': TEXT, 'detail': {'type': 'string'}, 'at': nullable(DATETIME), 'on': nullable(DAY),
             'tone': choice('done', 'alert')})
READ = obj({
    'revision': REVISION, 'case_revision': REVISION, 'station': nullable(choice('prepare', 'send', 'paid')),
    'texts': obj(dict.fromkeys(('prepare', 'send', 'paid'), nullable(TEXT))),
    'tag': nullable(obj({'text': TEXT, 'tone': choice('overdue', 'done', 'voided')})),
    'finance_lead': nullable(TEXT), 'invoice': nullable(INVOICE), 'prepare': PREPARE, 'send': SEND, 'paid': PAID,
    'contract': nullable(obj({'record': RECORD, 'stages': STAGES})), 'events': array(EVENT, limit=40),
})
SENT = obj({'send': SEND_ROW})


def _name(user):
    return (user.get_full_name() or user.get_username()) if user is not None else None


def _day(day):
    return f'{day:%a} {day.day} {day:%b %Y}' if day else None


def _short(day):
    return f'{day.day} {day:%b}' if day else None


def _money(currency, amount):
    from apps.pmo.sow_document import money

    return money(currency, Decimal(amount)) if amount is not None else None


def _text(value):
    """A money amount as the API writes it: a decimal string with two places ("8316000.00"); unknown stays null."""
    return format(Decimal(value).quantize(Decimal('0.01')), 'f') if value is not None else None


def _state(value):
    return {**payload(value), 'paid': _text(value['paid']), 'owed': _text(value['owed'])}


def _contact(invoice):
    """The client contact on the signed SOW (invoice_sends.contact reads only the invoice), with the billing contact's role."""
    from types import SimpleNamespace

    from apps.core.models import ClientContactRevision

    found = invoice_sends.contact(SimpleNamespace(invoice=invoice))
    if found is None:
        return None
    name, email = found
    billing = ClientContactRevision.objects.filter(case=invoice.case, purpose='billing', name=name,
        customer=invoice.preparation.coverage.customer, email=email).order_by('-number').first()
    return {'name': name, 'email': email, 'role': (billing.role or None) if billing else None}


def _proof(milestone):
    if milestone is None:
        return None
    shown = public_evidence(Evidence.objects.filter(pk=milestone.evidence_id)).values_list('body', flat=True).first()
    return (shown.strip().splitlines()[0][:160] or None) if shown else None


def _tax(invoice):
    values = invoice_sends.amounts(invoice)
    if values['basis']=='not_applied':
        return TAX
    if values['basis']=='unitemised':
        return 'Tax breakdown needs confirmation'
    return 'Tax included · ' + _money(invoice.currency, values['tax'])


def _invoice(work, invoice, issue, value, stage, finance, *, printable, billing):
    prep = invoice.preparation
    snapshot = prep.snapshot or {}
    milestone = stations._milestone(work) if invoice.pk == work.invoice_id else None
    number = of_issue(issue) if issue else None
    replaced = stations.chain(work.invoice)[-2] if invoice.pk != work.invoice_id else None
    contact = _contact(invoice)
    stages = value['stages'] if value else []
    currency = invoice.currency
    amount = _money(currency, invoice.amount) if finance else None
    total = _money(currency, value['total']) if value and finance else None
    due = signed_billing.due(invoice, issue)
    basis = (prep.result or {}).get('due_basis')
    planned = (snapshot.get('planned_milestone') or {}).get('name')
    line = (f'{value["project"]}: {stage["name"]}, {stage["percent"]}% of the fee under the signed SOW {value["reference"]}'
            if value and stage else invoice.reference)
    why = dict.fromkeys(WHY_KEYS)
    if value and stage:
        signed = _day(signed_billing._day(value['signed_on']))
        why.update(
            client=f'The client named on the signed SOW {value["reference"]}, signed {signed}.',
            contact=(f'{contact["name"]} received the signed SOW, so the invoice goes to them.' if contact else
                     'The signed SOW names no client email and the project has no billing contact yet.'),
            stage=(f'The billing split agreed at Costing and signed by the client bills {stage["percent"]}% '
                   + ('on signing.' if stage['on_signing'] else f'when {planned or "its milestone"} is complete.')),
            milestone=(f'{milestone.name} was marked complete by {_name(milestone.completed_by)}, which is what this stage bills on.'
                       if milestone else 'This stage is billed on signing, so no milestone is needed.' if stage['on_signing'] else None),
            line='What the invoice PDF prints: the project, the stage and its share of the signed fee.',
            amount=(f'{stage["percent"]}% of the signed SOW’s {total}, exactly as signed. No tax is added.' if finance else None),
            due=({'signing': f'Billed on signing, so it is due on the signing date, {signed}, or the day it is sent if that is later.',
                  'planned_end': f'{planned or "The milestone"} was planned to end {_day(signed_billing._day(snapshot.get("plan_date")))}; '
                                 'sent after that, it is due the day it is sent.',
                  'sent': 'The plan gives no earlier date, so it is due the day it is sent.'}.get(basis)),
            number=(f'Given when the invoice is approved and issued: PSL-INV, the year and the next running number.' if not number
                    else f'Replaces {replaced and of_invoice(replaced) or "the voided invoice"}.' if replaced else
                    'Given when the invoice was issued: PSL-INV, the year and the running number.'),
            payment_instructions='PSL’s bank details for client payments are not set yet. They print as PSL to confirm.')
    elif billing:
        line = billing['service']
        parts = billing['amounts']
        if parts['basis']=='itemised':
            periods = ', '.join(invoice_sends.billed_periods(invoice))
            line = f'{line} · {periods}'
            why['amount'] = (f'Accepted usage at the reviewed rates gives {_money(currency, parts["net"])} '
                             f'before tax. Tax of {_money(currency, parts["tax"])} is included once.')
        else:
            why['amount'] = 'Check the amount and tax against the approved billing evidence before sending.'
        why.update(client='Customer on the billing record.', contact='The billing contact for this customer.',
                   line='Service and period from the approved billing records.',
                   due='The due date on the billing record.', number='Assigned when the invoice is issued.')
    return {'billing': billing, 'id': invoice.pk, 'issue_id': issue.pk if issue else None,
            'number': number.number if number else None, 'draft_reference': invoice.reference,
            'replaces': of_invoice(replaced) if replaced else None,
            'project': value['project'] if value else invoice.case.title, 'client': value['client'] if value else prep.coverage.customer,
            'contract': value['reference'] if value else prep.coverage.contract, 'contract_total': _text(value['total']) if value and finance else None,
            'contact': contact,
            'stage': ({'name': stage['name'], 'percent': str(stage['percent']), 'on_signing': bool(stage['on_signing']),
                       'position': snapshot['stage'] + 1, 'count': len(stages)} if stage else None),
            'milestone': ({'name': milestone.name, 'completed_at': milestone.completed_at, 'completed_by': _name(milestone.completed_by),
                           'proof': _proof(milestone)} if milestone else None),
            'line': line, 'amount': _text(invoice.amount) if finance else None, 'currency': currency,
            'due_date': due.isoformat() if due else None, 'due_basis': basis if basis in ('signing', 'planned_end', 'sent') else None,
            'planned_milestone': planned, 'plan_date': snapshot.get('plan_date'), 'tax': _tax(invoice), 'payment_instructions': BANK_DETAILS,
            'drafted_by': 'Chidi' if invoice.pk == work.invoice_id else _name(invoice.actor), 'drafted_at': invoice.created_at,
            'pdf_url': f'/api/v1/work/{work.pk}/invoice-stations/pdf' if printable['pdf'] else None, 'why': why}


def _approved(invoice):
    review = InvoiceReview.objects.filter(invoice=invoice).select_related('actor').order_by('-pk').first()
    return {'by': _name(review.actor), 'at': review.created_at} if review and review.verdict == 'approve' else None


def _send_row(row):
    how = dict(InvoiceSend.HOW).get(row.how, row.how)
    return {'id': row.pk, 'kind': row.kind, 'how': row.how, 'how_label': how, 'sent_to': row.sent_to, 'address': row.address or None,
            'sent_on': row.sent_on.isoformat(), 'at': row.created_at, 'status': invoice_sends._status(row),
            'status_label': dict(InvoiceSend.STATUSES)[invoice_sends._status(row)], 'copy': row.copy, 'by': _name(row.actor),
            'note': row.error or None}


def _send(actor, case, issue, invoice, printable):
    sends = list(InvoiceSend.objects.filter(issue=issue).select_related('actor').order_by('-pk')[:20]) if issue else []
    delivery = printable and printable['delivery']
    contact = (delivery['recipient'],delivery['address']) if delivery and delivery['address'] else None
    set_up = invoice_email.configured()
    allowed = stations.holds(actor, case, stations.SEND_ACTIONS)
    voided = bool(issue) and invoice_state.of_invoice(invoice)['code'] == 'voided'
    unsettled = any(row.kind == 'email' and row.status in ('pending', 'unknown') for row in sends)
    subject = note = attachment = None
    if issue and contact:
        subject, note, attachment = invoice_sends.message(issue, contact[0], invoice_sends.sent_before(issue))
    issued_reason = ('Issue the invoice before sending a client copy.' if issue is None else
                     printable['hold'] or ('An earlier email needs checking. Check the mailbox before trying again.'
                                           if unsettled else None))
    email_reason = (issued_reason or ('This invoice was voided by a correction; send its replacement instead.' if voided else None)
                    or (None if allowed else 'Only Finance sends invoices.')
                    or (None if set_up else invoice_email.NOT_SET_UP)
                     or (None if contact else 'Add an email address for this customer or download the PDF and record how you sent it.')
                    or ('An earlier email of this invoice is not settled yet. Check the mailbox and settle it before sending again.'
                        if unsettled else None))
    record_reason = (issued_reason or ('This invoice was voided by a correction; send its replacement instead.' if voided else None)
                     or (None if allowed else 'Only Finance records how an invoice was sent.'))
    return {'email': {'set_up': set_up, 'to': {'name': contact[0], 'email': contact[1]} if contact else None, 'subject': subject,
                      'note': note, 'attachment': attachment},
            'can_email': email_reason is None, 'email_reason': email_reason, 'can_record': record_reason is None,
            'record_reason': record_reason, 'how': HOW, 'sends': [_send_row(row) for row in sends],
            'last_send_id': sends[0].pk if sends else None,
            'delivery_revision': delivery['revision'] if delivery else None}


PAID_DETAIL = re.compile(r'received on (?P<on>\d{2} \w{3} \d{4}), paid by (?P<how>.+), bank reference (?P<reference>.+?)\. '
                         r'(?:Proof: (?P<proof>.+) \(sha256 (?P<sha>[0-9a-f]{64})\)\.|No proof attached\.)$')


def _payments(issue):
    """The payments Finance recorded against the invoice (payment_records.record), from their allocations and the words it saved."""
    from apps.agents.models import CaseUpload
    from apps.finance import cash
    from apps.finance.models import CashAssignment

    rows = []
    for allocation in cash.allocations(issue=issue).select_related('lot__receipt', 'actor').order_by('pk')[:30]:
        receipt = allocation.lot.receipt
        assignment = CashAssignment.objects.filter(receipt=receipt).order_by('-pk').first()
        found = PAID_DETAIL.search(assignment.reason) if assignment else None
        received = receipt.payload.get('received_at')
        proof = None
        if found and found['sha']:
            upload = CaseUpload.objects.filter(case_id=issue.invoice.case_id, sha256=found['sha']).order_by('-pk').first()
            if upload:
                proof = {'name': upload.name, 'url': reverse('case_upload_download', args=[issue.invoice.case_id, upload.pk])}
        rows.append({'id': allocation.pk, 'amount': _text(allocation.amount), 'currency': issue.invoice.currency,
                     'received_on': timezone.localdate(datetime.fromisoformat(received)).isoformat() if received else None,
                     'how': found['how'] if found else None, 'reference': found['reference'] if found else None,
                     'recorded_by': _name(allocation.actor), 'recorded_at': allocation.created_at, 'proof': proof})
    return rows


def _alerted(case):
    """Who Finance's overdue alert reaches on this project: the people who prepare invoices here (finance.read and
    finance.billing.prepare), as invoice_state.alerts finds them."""
    from django.contrib.auth import get_user_model

    from apps.identity.models import Grant
    from apps.identity.team_models import StaffMembership

    users = get_user_model().objects.filter(is_active=True)
    ids = set(Grant.objects.filter(case=case, active=True).order_by().values_list('user_id', flat=True).distinct()[:200])
    ids |= set(StaffMembership.objects.filter(active=True, case__tenant=case.tenant, role__startswith='finance')
               .order_by().values_list('user_id', flat=True).distinct()[:50])
    roles = dict(StaffMembership.objects.filter(active=True, user_id__in=ids, role__startswith='finance')
                 .values_list('user_id', 'role'))
    out = []
    for user in users.filter(pk__in=ids).order_by('first_name', 'username')[:50]:
        if can(user, case, 'finance.read') and can(user, case, 'finance.billing.prepare'):
            role = {'finance-lead': 'Finance Lead', 'finance': 'Finance'}.get(roles.get(user.pk))
            out.append({'name': _name(user), 'role': role})
        if len(out) >= 10:
            break
    return out


def _correction(actor, work, case, invoice, issue, state):
    from apps.finance.models import FinancialCorrectionReview, InvoiceCorrectionAcceptance

    chain = stations.chain(work.invoice) if work.invoice_id else []
    shown = [{'reference': of_invoice(row) or row.reference, 'state': invoice_state.of_invoice(row)['label']} for row in chain]
    code = state['code'] if state else None
    voided = code == 'voided'
    correction = (InvoiceCorrection.objects.filter(issue=issue, kind='void').select_related('actor').order_by('-pk').first()
                  if issue else None)
    accepted = correction is not None and InvoiceCorrectionAcceptance.objects.filter(correction=correction).exists()
    pending = None
    if correction is not None and not accepted:
        review = FinancialCorrectionReview.objects.filter(correction=correction).order_by('-pk').values_list('verdict', flat=True).first()
        if review in (None, 'approve'):
            allowed = stations.holds(actor, case, stations.CORRECTION_REVIEW_ACTIONS)
            pending = {'reason': correction.reason, 'by': _name(correction.actor), 'at': correction.created_at, 'can_approve': allowed,
                       'approve_reason': None if allowed else 'Only the Finance Lead approves corrections.'}
    reason = (('The invoice can be corrected once it is approved and has its number.' if issue is None else None)
              or ('For usage and other charges, open the invoice to record a correction against its original charge.'
                  if invoice and invoice.preparation.kind != signed_billing.KIND else None)
              or ('This invoice is already voided.' if voided else None)
              or ('A correction is already waiting for the Finance Lead.' if pending else None)
              or ('Payments are recorded against this invoice. PSL to confirm how a payment is reversed before it can be voided.'
                  if code in ('paid', 'part_paid', 'unknown') else None)
              or (None if stations.holds(actor, case, stations.CORRECTION_ACTIONS) else 'Only Finance asks for a correction.'))
    replaced_by = chain[-1] if voided and len(chain) > 1 and chain[-1].pk != invoice.pk else None
    return {'can_request': reason is None, 'request_reason': reason,
            'can_approve': stations.holds(actor, case, stations.CORRECTION_REVIEW_ACTIONS), 'voided': voided,
            'replaced_by': (of_invoice(replaced_by) or replaced_by.reference) if replaced_by else None,
            'pending': pending, 'chain': shown}


def _events(work, invoice, issue, value, stage, approved, sends, payments, state):
    rows = []
    milestone = stations._milestone(work)
    if milestone:
        rows.append({'key': 'milestone', 'label': f'{milestone.name} completed', 'tone': 'done', 'at': milestone.completed_at,
                     'on': None, 'detail': f'By {_name(milestone.completed_by)}'})
        handoff = getattr(milestone, 'handoff', None)
        if handoff:
            rows.append({'key': 'alerted', 'label': 'Finance alerted', 'tone': 'done', 'at': handoff.received_at, 'on': None,
                         'detail': f'{milestone.name} is complete. The invoice is ready to prepare.'})
    if approved:
        rows.append({'key': 'approved', 'label': 'Approved', 'tone': 'done', 'at': approved['at'], 'on': None,
                     'detail': f'Chidi filled it in; {approved["by"]} approved it'})
    if issue:
        number = of_issue(issue)
        rows.append({'key': 'issued', 'label': f'Issued as {number.number}' if number else 'Issued', 'tone': 'done',
                     'at': issue.created_at, 'on': None, 'detail': _tax(invoice)})
    for row in reversed(sends):
        if row['status'] != 'sent':
            continue
        how = f'by email to {row["sent_to"]}' if row['kind'] == 'email' else f'{row["how_label"].lower()} to {row["sent_to"]}'
        rows.append({'key': f'send-{row["id"]}', 'label': ('A copy sent ' if row['copy'] else 'Sent ') + how, 'tone': 'done',
                     'at': row['at'], 'on': None,
                     'detail': ('From PSL Factory, with the PDF' if row['kind'] == 'email' else f'Recorded by {row["by"]}')})
    if state and state['due_date'] and state['code'] in ('overdue', 'paid', 'part_paid'):
        due = state['due_date']
        overdue_from = due + timedelta(days=1)
        paid_on = payments and payments[-1]['received_on']
        if state['code'] == 'overdue' or (paid_on and paid_on > due.isoformat()):
            rows.append({'key': 'overdue', 'label': 'Overdue', 'tone': 'alert', 'at': None, 'on': overdue_from.isoformat(),
                         'detail': f'Not marked paid by {_day(due)}. Finance alerted the next morning'})
    for row in payments:
        rows.append({'key': f'payment-{row["id"]}', 'label': 'Payment recorded', 'tone': 'done', 'at': row['recorded_at'], 'on': None,
                     'detail': f'{_money(row["currency"], row["amount"])} received' + (f' by {row["how"].lower()}' if row['how'] else '')
                               + f' · recorded by {row["recorded_by"]}'})
    if state and state['code'] == 'paid' and rows:
        rows[-1] = {**rows[-1], 'label': 'Paid in full'}
    if state and state['code'] == 'voided':
        rows.append({'key': 'voided', 'label': 'Voided', 'tone': 'alert', 'at': None, 'on': None,
                     'detail': 'Voided by an approved correction; it stays in History.'})
    return rows[:40]


def _texts(station, done_flags, state, sends):
    sent = next((row for row in reversed(sends) if row['status'] == 'sent'), None)
    texts = {'prepare': None, 'send': None, 'paid': None}
    # the boards: "Sent 15 Apr" while the invoice waits for its payment; once money comes in the Send block reads Done
    if done_flags.get('send') and sent and state and state['code'] in ('sent', 'overdue'):
        texts['send'] = f'Sent {_short(parse_date(sent["sent_on"]))}'
    if state:
        code = state['code']
        if code == 'paid':
            texts['paid'] = f'Paid in full · {_short(state["paid_on"])}' if state.get('paid_on') else 'Paid in full'
        elif station == 'paid' and code == 'overdue':
            texts['paid'] = ('Part-paid' if state['paid'] else
                             f'Overdue · {state["days_overdue"]} day{"" if state["days_overdue"] == 1 else "s"}')
        elif station == 'paid' and code == 'part_paid':
            texts['paid'] = 'Part-paid'
        elif station == 'paid' and code == 'sent' and state['due_date']:
            texts['paid'] = f'Due {_short(state["due_date"])}'
        elif code == 'voided':
            texts['paid'] = 'Voided'
    return texts


@endpoint(response=READ, summary='Read the invoice’s three stations (Prepare, Send, Paid) for this reader')
def read(request, work_id):
    from apps.workflows import line_stations

    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != FINANCE_INVOICE:
        raise Http404
    case = work.case
    for action in ('case.read', 'finance.read'):
        require(actor, case, action)
    invoice = stations.following(work)
    if invoice is not None:
        from apps.finance.fixed_charge import preparation_access

        preparation_access(actor, invoice.preparation)
    issue = stations.issue_of(invoice)
    value, stage = signed_billing.stage_invoice(invoice) if invoice is not None else (None, None)
    walked = line_stations.progress(work, row)
    station = walked[1] if walked else None
    flags = stations.done(work, row)
    state = invoice_state.of_invoice(invoice) if issue is not None else None
    if state and state['code'] == 'paid':
        from apps.finance import cash

        last = cash.allocations(issue=issue).order_by('-created_at').values_list('created_at', flat=True).first()
        state = {**state, 'paid_on': timezone.localdate(last) if last else None}
    held = stations.hold(work, row) if invoice is None or invoice.pk == work.invoice_id else None
    approved = _approved(invoice) if invoice is not None else None
    can_approve, approve_reason = stations.can_approve(actor, work, row, invoice)
    step = line_stations.invoice_step(work, row)
    ready = invoice is not None and (invoice.pk != work.invoice_id or getattr(step, 'key', None) == 'review')
    prepare_state = 'issued' if issue else 'approved' if approved else 'held' if held else 'ready' if ready else 'drafting'
    printable = invoice_dispatch.printable(actor,invoice,issue) if invoice else None
    billing = invoice_sends.review_details(invoice) if invoice else None
    if billing and invoice.pk == work.invoice_id and not row.get('review_needs_update'):
        from apps.agents.usage_invoice_review import coordinator_check
        from apps.identity.factory_access import finance_lead_membership
        if finance_lead_membership(actor,case) and invoice.preparation.kind=='usage':
            check = coordinator_check(work,actor)
            if check:
                billing['check'] = check
    send = _send(actor, case, issue, invoice, printable)
    payments = _payments(issue) if issue else []
    paid_reason = (('Payments are recorded once the invoice is sent.' if issue is None else None)
                   or ('This invoice was voided by a correction; record the payment against its replacement.'
                       if state and state['code'] == 'voided' else None)
                   or ('Nothing is owed on this invoice.' if state and state['code'] == 'paid' else None)
                   or (None if stations.holds(actor, case, stations.PAYMENT_ACTIONS) else 'Only Finance records payments.'))
    billing_stages, facts = invoice_state.billing(case) if stage or not invoice else ([],None)
    routing = row.get('routing') or {}
    from django.contrib.auth import get_user_model

    lead = get_user_model().objects.filter(pk__in=(routing.get('eligible_principals') or [])[:1]).first()
    milestone = stations._milestone(work)
    tag = None
    if state and state['code'] == 'overdue':
        days = f'Overdue · {state["days_overdue"]} day{"" if state["days_overdue"] == 1 else "s"}'
        tag = {'text': ('Part-paid · balance overdue' if state['paid'] else days).upper(), 'tone': 'overdue'}
    elif state and state['code'] == 'voided':
        tag = {'text': 'VOIDED', 'tone': 'voided'}
    return {
        'revision': work.revision, 'case_revision': case.revision, 'station': station, 'texts': _texts(station, flags, state, send['sends']),
        'tag': tag, 'finance_lead': _name(lead),
        'invoice': _invoice(work, invoice, issue, value, stage, True,
                            printable=printable,billing=billing) if invoice is not None else None,
        'prepare': {'state': prepare_state, 'doing': stations.step_text(work, row) if invoice is None or invoice.pk == work.invoice_id else None,
                    'held': held, 'can_approve': can_approve and held is None, 'approve_reason': (held['reason'] if held else approve_reason),
                    'can_refresh': _can_refresh(work, row),
                    'replacement': invoice is not None and invoice.pk != work.invoice_id, 'approved': approved,
                    'alerted_at': getattr(getattr(milestone, 'handoff', None), 'received_at', None)},
        'send': send,
        'paid': {'state': _state({k: v for k, v in state.items() if k != 'paid_on'}) if state else None, 'payments': payments,
                 'can_record': paid_reason is None, 'record_reason': paid_reason,
                 'alerted': _alerted(case) if state and state['code'] == 'overdue' else [],
                 'alerted_on': (state['due_date'] + timedelta(days=1)).isoformat() if state and state['code'] == 'overdue' else None,
                 'correction': _correction(actor, work, case, invoice, issue, state)},
        'contract': {'record': record(facts), 'stages': stage_rows(billing_stages)} if facts else None,
        'events': _events(work, invoice, issue, value, stage, approved, send['sends'], payments, state),
    }


def _can_refresh(work, row):
    """The approval request was put together under rules, assignments or an invoice that have since changed (review_needs_update),
    and this reader may carry the work on: Put it together again reruns the step that opens the approval request (14 Dec 2026)."""
    return bool(row.get('review_needs_update') and row.get('can_advance')) and work.invoice_id is not None and not (
        work.lease_until and work.lease_until > timezone.now())


# --- commands --------------------------------------------------------------------------------------------------------------------

def _current(actor, work_id):
    work = require_line(actor, work_id, FINANCE_INVOICE)
    invoice = stations.following(work)
    if invoice:
        from apps.finance.fixed_charge import preparation_access
        require(actor, work.case, 'finance.read')
        preparation_access(actor,invoice.preparation)
    return work, invoice, stations.issue_of(invoice)


def _issued(issue):
    if issue is None:
        raise Problem(409, 'not_issued', 'The invoice is not approved and issued yet.')
    return issue


@endpoint(method='POST', request=obj({'expected_revision': REVISION, 'case_revision': REVISION}),
          response=obj({'work_id': ID, 'invoice_id': ID, 'approved_by': TEXT, 'issued': BOOLEAN}),
          summary='Approve the invoice on Prepare: the Finance Lead’s review of Chidi’s invoice, or of a correction’s replacement')
def approve(request, work_id, *, body):
    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    if invoice is None:
        raise Problem(409, 'not_drafted', 'Chidi is still filling the invoice in.')
    if issue is not None or InvoiceReview.objects.filter(invoice=invoice, verdict='approve').exists():
        raise Problem(409, 'already_approved', 'This invoice is already approved.')
    for action in ('finance.read', 'finance.invoice.review', 'evidence.add'):
        if not can(actor, work.case, action):
            raise Problem(403, 'forbidden', 'Only the Finance Lead approves invoices.')
    proof_basis = ('accepted usage and its reviewed charge lines' if invoice.preparation.kind=='usage' else
                   'the signed billing stage' if invoice.preparation.kind==signed_billing.KIND else 'the billing evidence')
    statement = (f'{_name(actor)} approved invoice {invoice.reference} ({_money(invoice.currency,invoice.amount)}) '
                 f'against {proof_basis}. Invoice version {invoice.version}, record {invoice.sha256}.')
    if invoice.pk != work.invoice_id:
        return _approve_replacement(actor, work, invoice, statement, body['case_revision'])
    with transaction.atomic():
        current = FactoryWork.objects.select_for_update(of=('self',)).get(pk=work.pk)
        if current.revision != body['expected_revision']:
            raise Problem(409, 'stale_version', 'The invoice changed since you opened it. Check it again before approving.')
        task = HumanTask.objects.filter(case=work.case, kind='factory_review', status='open', context__work=work.pk,
                                        factory_key__startswith=f'factory:{work.pk}:').select_related('claimed_by').order_by('-pk').first()
        if task is None:
            raise Problem(409, 'not_ready', 'Chidi is still putting the invoice together for approval.')
        if task.claimed_by_id not in (None, actor.pk):
            raise Problem(409, 'claimed_by_other', f'{_name(task.claimed_by)} is approving this invoice.')
        try:
            if task.claimed_by_id is None:
                task = factory.claim_task(actor, task.pk, task.revision)
            proof = add_evidence(actor, work.case_id, 'invoice_review', statement, f'psl:invoice-station-approval:{work.pk}')
            factory.decide(actor, task.pk, task.revision, 'approve', proof.pk, 'Approved on the invoice page.')
        except PermissionDenied:
            raise Problem(403, 'forbidden', 'Only the Finance Lead named for this project approves invoices.') from None
    # the factory carries on by itself: it issues the invoice with its PSL-INV number and files it (background work)
    from apps.workflows import factory_progress

    work.refresh_from_db()
    try:
        if factory_progress.invoice_release_ready(work) and not FactoryWork.objects.filter(
                pk=work.pk, background_progress__status__in=factory_progress.ACTIVE).exists():
            factory_progress.queue_invoice_release(actor, work.pk, work.revision)
    except (ValidationError, PermissionDenied):
        pass
    return {'work_id': work.pk, 'invoice_id': invoice.pk, 'approved_by': _name(actor), 'issued': False}


@endpoint(method='POST', request=obj({'expected_revision': REVISION}), response=obj({'work_id': ID, 'state': TEXT}),
          summary='Put the approval request together again after a rule, an assignment or the invoice changed (Prepare, held)')
def refresh(request, work_id, *, body):
    """The old work page's Update Finance review, on Prepare: Chidi reruns the step that opens the Finance Lead's approval request.
    The out-of-date request is returned, never decided; nothing is approved, issued or sent here."""
    actor = request.user
    work, row, _ = observed_work(actor, work_id)
    if work.definition != FINANCE_INVOICE:
        raise Http404
    if not _can_refresh(work, row):
        raise Problem(409, 'nothing_to_refresh', 'The approval request is current: there is nothing to put together again.')
    if work.revision != body['expected_revision']:
        raise Problem(409, 'stale_version', 'The invoice changed since you opened it. Open it again.')
    try:
        factory.advance(actor, work.pk, body['expected_revision'])
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only Finance can put the invoice together again.') from None
    work.refresh_from_db()
    return {'work_id': work.pk, 'state': work.status}


def _approve_replacement(actor, work, invoice, statement, expected):
    from apps.finance import invoice_replacements, invoices

    if work.case.revision != expected:
        raise Problem(409, 'stale_version', 'The invoice changed since you opened it. Check it again before approving.')
    try:
        proof = add_evidence(actor, work.case_id, 'invoice_review', statement, f'psl:invoice-station-approval:{work.pk}:{invoice.pk}')
        work.case.refresh_from_db(fields=['revision'])
        invoices.review(actor, work.case_id, invoice.pk, 'Finance', 'approve', proof.pk, 'Approved the replacement on the invoice page.',
                        work.case.revision)
        invoice_replacements.issue(actor, work.case_id, invoice.pk)
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only the Finance Lead approves invoices and corrections.') from None
    return {'work_id': work.pk, 'invoice_id': invoice.pk, 'approved_by': _name(actor), 'issued': True}


@endpoint(method='POST', request=obj({'last_send_id': nullable(ID), 'delivery_revision': invoice_dispatch.PIN}),
          response=SENT, status=201,
          summary='Send the issued invoice by email from PSL Factory to the client contact on the signed SOW, with its PDF')
def email(request, work_id, *, body):
    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    _issued(issue)
    for action in stations.SEND_ACTIONS:
        if not can(actor, work.case, action):
            raise Problem(403, 'forbidden', 'Only Finance sends invoices.')
    _fresh_sends(issue, body['last_send_id'], body['delivery_revision'])
    if not invoice_email.configured():
        raise Problem(422, 'email_not_set_up', invoice_email.NOT_SET_UP)
    try:
        row = invoice_sends.send_email(actor, work.case_id, issue.pk, expected=body['delivery_revision'])
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only Finance sends invoices.') from None
    if row.status == 'failed':
        raise Problem(422, 'email_not_sent', f'The email was not sent: {row.error} Nothing left PSL Factory; try again or send it yourself.')
    return {'send': _send_row(row)}


def _fresh_sends(issue, last, expected):
    newest = InvoiceSend.objects.filter(issue=issue).order_by('-pk').values_list('pk', flat=True).first()
    if (newest != last or not of_issue(issue)
            or invoice_sends.delivery_state(issue)['revision'] != expected):
        raise Problem(409, 'stale_version', 'The document, recipient or delivery changed. Review it again.')


@endpoint(method='POST', request=obj({'how': choice(*dict(InvoiceSend.HOW)), 'sent_to': {**TEXT, 'maxLength': 160},
                                      'delivery_revision': invoice_dispatch.PIN,
                                      'sent_on': DAY, 'address': {'type': 'string', 'maxLength': 300}, 'last_send_id': nullable(ID)},
                                     optional=('address',)),
          response=SENT, status=201, summary='Record that Finance sent the issued invoice by hand: how, to whom and when')
def record_sent(request, work_id, *, body):
    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    _issued(issue)
    for action in stations.SEND_ACTIONS:
        if not can(actor, work.case, action):
            raise Problem(403, 'forbidden', 'Only Finance records how an invoice was sent.')
    _fresh_sends(issue, body['last_send_id'], body['delivery_revision'])
    try:
        row = invoice_sends.record_sent(actor, work.case_id, issue.pk, body['how'], body['sent_to'], parse_date(body['sent_on']),
                                        body.get('address', ''), expected=body['delivery_revision'])
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only Finance records how an invoice was sent.') from None
    return {'send': _send_row(row)}


@endpoint(media_type='application/pdf', response={'type': 'string', 'format': 'binary'},
          summary='Download the issued invoice’s PDF (a copy once it has been sent)')
def pdf(request, work_id):
    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    if issue is None or of_issue(issue) is None:
        raise Http404
    filename, data = invoice_sends.pdf(actor, work.case_id, issue.pk)
    response = HttpResponse(data, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Cache-Control'] = 'private, no-store'
    return response


DUPLICATE = ('already registered', 'concurrently registered', 'changed facts', 'already allocated', 'semantic key',
             'already has this assignment')


@endpoint(method='POST', multipart=True, status=201,
          request=obj({'amount': {**TEXT, 'maxLength': 40}, 'received_on': DAY, 'how': {**TEXT, 'maxLength': 100},
                       'bank_reference': {**TEXT, 'maxLength': 100}, 'proof': {'type': 'string', 'format': 'binary'}},
                      optional=('proof',)),
          response=obj({'paid': TEXT, 'owed': TEXT, 'state': STATE}),
          summary='Record a client payment against the issued invoice: part payments allowed, an overpayment refused')
def record_payment(request, work_id):
    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    _issued(issue)
    for action in stations.PAYMENT_ACTIONS:
        if not can(actor, work.case, action):
            raise Problem(403, 'forbidden', 'Only Finance records payments.')
    received_on = parse_date(request.POST.get('received_on', ''))
    if received_on is None:
        raise Problem(422, 'invalid_input', 'Enter the date the payment was received.', fields=[{'name': 'received_on',
                      'message': 'This isn’t in the form expected, such as a date.'}])
    state = invoice_state.of_invoice(invoice)
    if state['code'] == 'paid':
        raise Problem(409, 'already_paid', 'Nothing is owed on this invoice: it is paid in full.')
    try:
        result = payment_records.record(actor, work.case_id, issue.pk, request.POST['amount'], received_on, request.POST['how'],
                                        request.POST['bank_reference'], proof=request.FILES.get('proof'))
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only Finance records payments.') from None
    except ValidationError as exc:
        message = exc.messages[0]
        if message == payment_records.OVERPAID:
            raise Problem(422, 'overpaid', message, fields=[{'name': 'amount', 'message': message}]) from None
        if any(part in message for part in DUPLICATE):
            raise Problem(409, 'duplicate_payment', 'This payment is already recorded: the same invoice, date and bank reference.') from None
        raise
    return {'paid': _text(result['paid']), 'owed': _text(result['owed']), 'state': _state(invoice_state.of_invoice(invoice))}


@endpoint(method='POST', request={'oneOf': [
    obj({'action': {'const': 'request'}, 'reason': {**TEXT, 'maxLength': 2000}, 'case_revision': REVISION}),
    obj({'action': {'const': 'approve'}, 'case_revision': REVISION}),
]}, response=obj({'state': choice('requested', 'replaced'), 'replacement_id': nullable(ID)}),
          summary='Correct the issued invoice: void it with a reason and prepare its replacement (the Finance Lead approves the void)')
def correction(request, work_id, *, body):
    """F01 board 5: the reason, then "Approve void and prepare replacement". A Finance member who may not approve asks for the
    correction and it waits for the Finance Lead ('approve'); the Finance Lead may approve her own (14 Dec 2026)."""
    from apps.finance import invoice_replacements

    actor = request.user
    work, invoice, issue = _current(actor, work_id)
    _issued(issue)
    case = work.case
    approver = stations.holds(actor, case, stations.CORRECTION_REVIEW_ACTIONS)
    if body['action'] == 'request':
        if not stations.holds(actor, case, stations.CORRECTION_ACTIONS):
            raise Problem(403, 'forbidden', 'Only Finance asks for a correction.')
        code = invoice_state.of_invoice(invoice)['code']
        if code == 'voided':
            raise Problem(409, 'wrong_state', 'This invoice is already voided.')
        if code in ('paid', 'part_paid', 'unknown') or (code == 'overdue' and invoice_state.of_invoice(invoice)['paid']):
            raise Problem(409, 'wrong_state', 'Payments are recorded against this invoice. PSL to confirm how an invoice with '
                                              'payments is corrected.')
        if _pending_correction(issue):
            raise Problem(409, 'wrong_state', 'A correction is already waiting for the Finance Lead.')
        if case.revision != body['case_revision']:
            raise Problem(409, 'stale_version', 'The invoice changed since you opened it. Check it again.')
        try:
            pending = invoice_replacements.request_void(actor, case.pk, issue.pk, body['reason'].strip(), case.revision)
        except PermissionDenied:
            raise Problem(403, 'forbidden', 'Only Finance asks for a correction.') from None
        if not approver:
            return {'state': 'requested', 'replacement_id': None}
    else:
        if not approver:
            raise Problem(403, 'forbidden', 'Only the Finance Lead approves corrections.')
        pending = _pending_correction(issue)
        if pending is None:
            raise Problem(409, 'wrong_state', 'No correction is waiting for approval on this invoice.')
        if case.revision != body['case_revision']:
            raise Problem(409, 'stale_version', 'The invoice changed since you opened it. Check it again.')
    try:
        replacement = _void_and_replace(actor, work, invoice, issue, pending)
    except PermissionDenied:
        raise Problem(403, 'forbidden', 'Only the Finance Lead approves corrections.') from None
    return {'state': 'replaced', 'replacement_id': replacement.pk}


def _void_and_replace(actor, work, invoice, issue, pending):
    """The Finance Lead's approval of the void (financial_reviews), the void through its reserved effect, then the replacement's
    draft for the same stage naming the voided invoice (invoice_replacements). Each step checks its own permission."""
    from apps.finance import financial_reviews, invoice_replacements
    from apps.finance.models import FinancialCorrectionReview

    case = work.case
    if FinancialCorrectionReview.objects.filter(correction=pending).order_by('-pk').values_list('verdict', flat=True).first() != 'approve':
        proof = add_evidence(actor, case.pk, 'financial_correction_review',
                             f'{_name(actor)} approved voiding invoice {of_invoice(invoice)} on the invoice page: {pending.reason}',
                             f'psl:invoice-station-correction:{pending.pk}')
        case.refresh_from_db(fields=['revision'])
        financial_reviews.review(actor, case.pk, 'invoice', pending.pk, 'Finance', 'approve', proof.pk,
                                 'Void approved on the invoice page.', case.revision)
    case.refresh_from_db(fields=['revision'])
    invoice_replacements.void(actor, case.pk, pending.pk, case.revision)
    case.refresh_from_db(fields=['revision'])
    return invoice_replacements.prepare_replacement(actor, case.pk, issue.pk, _replacement_reference(work), case.revision)


def _pending_correction(issue):
    from apps.finance.models import FinancialCorrectionReview, InvoiceCorrectionAcceptance

    row = InvoiceCorrection.objects.filter(issue=issue, kind='void').order_by('-pk').first()
    if row is None or InvoiceCorrectionAcceptance.objects.filter(correction=row).exists():
        return None
    verdict = FinancialCorrectionReview.objects.filter(correction=row).order_by('-pk').values_list('verdict', flat=True).first()
    return row if verdict in (None, 'approve') else None


def _replacement_reference(work):
    base = re.sub(r'-R\d+$', '', work.invoice.reference)[:90]
    return f'{base}-R{len(stations.chain(work.invoice))}'
