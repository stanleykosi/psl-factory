"""One plain state for an invoice or a billing stage, and Finance's alerts (13 Dec 2026, design engineer).

The state is derived each time from the records: the stage's milestone and hand-off, the preparation, the invoice, its issue,
and the cash Finance allocated to it. Nothing is stored, so it cannot drift from them.

Ready to prepare · Draft · Issued · Sent (with its due date) · Overdue (with the days) · Part paid · Paid. A stage that cannot be billed
yet is Not due yet; a balance that cannot be read is Awaiting verification (unknown is never zero). An invoice is due on its date,
or on the day of issue when that is later, and is overdue from the next day while it is unpaid; there is no payment window.
"""
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.core.read_budget import ReadBudget
from apps.documents.contracts import digest

from . import invoice_numbers, signed_billing
from .invoice_numbers import reference
from .models import BillingCoverage, Invoice, InvoiceReview


LABELS = {'waiting': 'Not due yet', 'ready': 'Ready to prepare', 'draft': 'Draft', 'issued': 'Issued', 'sent': 'Sent', 'overdue': 'Overdue',
          'part_paid': 'Part paid', 'paid': 'Paid', 'voided': 'Voided', 'unknown': 'Awaiting verification'}
ALERT_LIMIT = 20


def _days(count):
    return f'{count} day' + ('' if count == 1 else 's')


def _date(day):
    return f'{day.day} {day:%b %Y}'


def _money(currency, amount):
    from apps.pmo.sow_document import money

    return money(currency, Decimal(amount))


def state(code, *, detail='', due_date=None, days_overdue=None, paid=None, owed=None):
    return {'code': code, 'label': LABELS[code], 'detail': detail, 'due_date': due_date, 'days_overdue': days_overdue,
            'paid': paid, 'owed': owed}


def of_invoice(invoice, as_of=None, *, budget=None, balance=None, amounts=True):
    """Keep registration, confirmed client dispatch and settlement distinct."""
    from .project_money import balance as read_balance

    as_of = as_of or timezone.localdate()
    issue = getattr(invoice, 'invoiceissue', None)
    if issue is None:
        review = InvoiceReview.objects.filter(invoice=invoice).order_by('-pk').values_list('verdict', flat=True).first()
        return state('draft', due_date=invoice.due_date,
                     detail='Approved. Ready to issue.' if review == 'approve' else 'Waiting for the Finance Lead’s approval.')
    paid, owed, entries = balance if balance is not None else read_balance(invoice, budget or ReadBudget(), include_sources=False)[:3]
    due = signed_billing.due(invoice, issue)
    shown = (lambda value: value) if amounts else (lambda value: None)
    money = lambda value: _money(invoice.currency, value)
    if any(item.correction.kind == 'void' for item in entries):
        return state('voided', detail='Voided by an accepted correction.', due_date=due)
    if owed is None:
        return state('unknown', detail='The payments recorded against it need reconciling.', due_date=due, paid=shown(paid))
    if owed == 0:
        return state('paid', detail=f'Paid in full ({money(paid)}).' if amounts else 'Paid in full.', due_date=due,
                     paid=shown(paid), owed=shown(owed))
    part = f' {money(paid)} paid, {money(owed)} owed.' if amounts and paid else ''
    if due is not None and as_of > due:
        days = (as_of - due).days
        return state('overdue', detail=f'{_days(days)} overdue.{part}', due_date=due, days_overdue=days, paid=shown(paid), owed=shown(owed))
    when = f'Due {_date(due)}.' if due else 'No due date is recorded.'
    if paid > 0:
        return state('part_paid', detail=f'{when}{part}', due_date=due, paid=shown(paid), owed=shown(owed))
    if invoice_numbers.sent_on(invoice) is None:
        return state('issued', detail='No client send confirmed. ' + when, due_date=due, paid=shown(paid), owed=shown(owed))
    return state('sent', detail=when, due_date=due, paid=shown(paid), owed=shown(owed))


def current(attached):
    """The stage's invoice that counts: the one sent, else its newest draft. A correction's replacement counts instead of
    the voided invoice it replaces, from its draft on (PSL's invoice rules, 14 Dec 2026)."""
    rows = list(attached)
    replaced = {(row.preparation.snapshot or {}).get('replaces') for row in rows} - {None}
    live = [row for row in rows if getattr(getattr(row, 'invoiceissue', None), 'pk', None) not in replaced]
    issued = [row for row in live if getattr(row, 'invoiceissue', None) is not None]
    rows = issued or live
    return max(rows, key=lambda row: row.pk) if rows else None


def ready_text(row, currency, *, amounts=True):
    invoice = f'Invoice {_money(currency, row["amount"])}' if amounts else 'The invoice'
    if row['on_signing']:
        return f'The SOW is signed. {invoice} for {row["name"]} is ready to prepare.'
    return f'{row["planned"].name} is complete. {invoice} is ready to prepare.'


def of_stage(row, invoice, currency, as_of=None, *, budget=None, amounts=True):
    """A billing stage of the signed SOW: its invoice's state, else Ready to prepare or Not due yet."""
    if invoice is not None:
        return of_invoice(invoice, as_of, budget=budget, amounts=amounts)
    if row['ready']:
        return state('ready', detail=ready_text(row, currency, amounts=amounts), due_date=row['plan_date'])
    if row['milestone']:
        detail = f'{row["planned"].name} is complete and on its way to Finance.'
    elif row['planned']:
        detail = f'Bills when {row["planned"].name} is complete.'
    else:
        detail = 'Bills when its milestone is complete; the confirmed plan does not place it yet.'
    return state('waiting', detail=detail, due_date=row['plan_date'])


def _stage_rows(case, amounts, as_of):
    """(coverage, terms, [(stage row, its current invoice, the stage as sent)]) of the signed record, or (None, None, [])."""
    coverage, value = signed_billing.record(case)
    if coverage is None:
        return None, None, []
    by_stage = signed_billing.invoices_by_stage(coverage, signed_billing.latest_invoices(coverage))
    out = []
    for row in signed_billing.stages(coverage, value):
        invoice = current(by_stage.get(row['position'], []))
        out.append((row, invoice, {
            'position': row['position'] + 1, 'name': row['name'], 'percent': row['percent'], 'on_signing': row['on_signing'],
            'milestone': row['planned'].name if row['planned'] else None,
            'amount': row['amount'] if amounts else None, 'currency': value['currency'],
            'invoice_reference': reference(invoice) if invoice and amounts else None,
            'state': of_stage(row, invoice, value['currency'], as_of, amounts=amounts)}))
    return coverage, value, out


def _sent_paid(invoice, stage):
    """The day the invoice was sent, and the day of the last cash allocated to it once it is paid in full."""
    from . import cash

    issue = getattr(invoice, 'invoiceissue', None) if invoice else None
    if issue is None:
        return None, None
    paid = None
    if stage['state']['code'] == 'paid':
        last = cash.allocations(issue=issue).order_by('-created_at').values_list('created_at', flat=True).first()
        paid = timezone.localdate(last) if last else None
    return invoice_numbers.sent_on(invoice), paid


def stage_list(case, *, amounts=True, as_of=None):
    """Each billing stage of the project's signed SOW with its plain state, in the SOW's order ([] without a signed record)."""
    return [stage for _, _, stage in _stage_rows(case, amounts, as_of)[2]]


APPROVERS = {'PM': 'PM', 'PMO Lead': 'PMO Lead', 'Head of PMO': 'PMO Lead', 'Finance': 'Finance Lead', 'CEO': 'CEO'}


def _approvers(value):
    """Who approved the price and split at Costing, in the order of the approval chain, from the approvals on the signed proposal."""
    from apps.pmo.commercial import ROLES, latest_decisions
    from apps.pmo.commercial_models import ClientResponse

    response = ClientResponse.objects.select_related('revision').filter(pk=value['response']).first()
    if response is None:
        return []
    given = {APPROVERS.get(role, role) for role, d in latest_decisions(response.revision).items() if d.verdict == 'approve'}
    return [APPROVERS.get(role, role) for role in ROLES if APPROVERS.get(role, role) in given]


def _facts(case, coverage, value, rows, amounts):
    """The signed record's own facts and totals for the Money tab. Amounts and the billing contact need Finance read."""
    from apps.core.models import ClientContactRevision
    from apps.pmo.commercial_models import ClientResponse
    from apps.pmo.plan_revision_models import PlanRevision

    response = ClientResponse.objects.select_related('actor').filter(pk=value['response']).first()
    plan = PlanRevision.objects.filter(case=case).order_by('-packet_id', '-number').values_list('number', flat=True).first()
    contact = (ClientContactRevision.objects.filter(case=case, purpose='billing', customer=coverage.customer).order_by('-number').first()
               if amounts else None)
    totals = {'contract': None, 'invoiced': None, 'paid': None, 'left_to_invoice': None}
    if amounts:
        sent = [(invoice, stage) for _, invoice, stage in rows
                if invoice is not None and stage['state']['code'] in ('issued', 'sent', 'overdue', 'part_paid', 'paid', 'unknown')]
        cents = lambda amount: amount.quantize(Decimal('0.01'))
        contract = Decimal(value['total'])
        invoiced = cents(sum((invoice.amount for invoice, _ in sent), Decimal(0)))
        unreadable = any(stage['state']['code'] == 'unknown' or stage['state']['paid'] is None for _, stage in sent)
        totals = {'contract': contract, 'invoiced': invoiced, 'left_to_invoice': contract - invoiced,
                  'paid': None if unreadable else cents(sum((stage['state']['paid'] for _, stage in sent), Decimal(0)))}
    return {'reference': value['reference'], 'version': value['document_number'], 'signed_on': date.fromisoformat(value['signed_on']),
            'recorded_by': (response.actor.get_full_name() or response.actor.get_username()) if response else None,
            'contact': {'name': contact.name, 'role': contact.role or None} if contact else None,
            'approvers': _approvers(value), 'plan_version': plan, 'currency': value['currency'],
            'basis': 'fixed price, billed by milestone', **totals}


def billing(case, *, amounts=True, as_of=None):
    """(stages, record facts) for the project page: each stage with its state and sent and paid days, and the signed record's totals.
    ([], None) without a signed record."""
    coverage, value, rows = _stage_rows(case, amounts, as_of)
    if coverage is None:
        return [], None
    stages = []
    for _, invoice, stage in rows:
        sent, paid = _sent_paid(invoice, stage) if amounts else (None, None)
        stages.append({**stage, 'sent_on': sent, 'paid_on': paid})
    return stages, _facts(case, coverage, value, rows, amounts)


def alerts(actor):
    """Finance's alerts: a billing stage ready to prepare, and an invoice sent and unpaid the day after it was due (one per invoice).

    For the people who prepare invoices on the project (finance.read and finance.billing.prepare). Email and WhatsApp follow each
    person's alert settings through the existing alert delivery."""
    from django.urls import reverse

    from apps.core.presentation import workspace_name
    from apps.core.workbench import granted
    from apps.pmo.sow_document import names

    from .fixed_charge import preparation_access

    if not actor.is_authenticated or not actor.is_active:
        return []
    cases = granted(actor, ['finance.read', 'finance.billing.prepare']).filter(kind='project')
    today = timezone.localdate()
    rows = []
    records = BillingCoverage.objects.filter(case__in=cases.values('pk'), evidence__source__startswith=signed_billing.SOURCE)
    for case_id in records.order_by('-pk').values_list('case_id', flat=True).distinct()[:ALERT_LIMIT]:
        case = cases.model.objects.get(pk=case_id)
        coverage, value = signed_billing.record(case)
        if coverage is None:
            continue
        by_stage = signed_billing.invoices_by_stage(coverage, signed_billing.latest_invoices(coverage))
        for row in signed_billing.stages(coverage, value):
            if not row['ready'] or by_stage.get(row['position']):
                continue
            at = row['handoff'].received_at if row['handoff'] else coverage.created_at
            rows.append({'key': digest(['invoice-ready', coverage.pk, row['position']]), 'label': 'Invoice ready to prepare',
                         'subject': workspace_name(case), 'detail': ready_text(row, value['currency']),
                         'url': reverse('design_project', args=[case.pk]), 'group': 'action', 'at': at, 'target_kind': 'invoice_ready',
                         'api_url': f'/api/v1/projects/{case.pk}'})
    issued = Invoice.objects.filter(case__in=cases.values('pk'), invoiceissue__isnull=False, due_date__lt=today)
    sent = invoice_numbers.with_register(issued).select_related('case', 'preparation__coverage').order_by('-pk')[:ALERT_LIMIT * 2]
    for invoice in sent:
        try:
            preparation_access(actor, invoice.preparation)
            current_state = of_invoice(invoice, today)
        except (PermissionDenied, ValidationError):
            continue
        if current_state['code'] != 'overdue':
            continue
        terms = signed_billing.terms(invoice.preparation.coverage) if invoice.preparation.kind == signed_billing.KIND else None
        client = terms['client'] if terms else names(invoice.case)[0]
        rows.append({'key': digest(['invoice-overdue', invoice.invoiceissue.pk]), 'label': 'Invoice overdue',
                     'subject': workspace_name(invoice.case),
                     'detail': f'{reference(invoice)} for {client} is {_days(current_state["days_overdue"])} overdue',
                     'url': reverse('design_project', args=[invoice.case_id]), 'group': 'action', 'at': invoice.invoiceissue.created_at,
                     'target_kind': 'invoice_overdue', 'api_url': f'/api/v1/projects/{invoice.case_id}'})
        if len(rows) >= ALERT_LIMIT * 2:
            break
    return rows

