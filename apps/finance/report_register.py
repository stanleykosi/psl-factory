"""Finance Lead selection of issued project invoices for the receivables schedule."""
import json
from datetime import datetime, time
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from apps.core.models import Case
from apps.core.services import event
from apps.documents.contracts import digest
from apps.identity.factory_access import finance_lead_membership, role_cases
from apps.policy.organisation_rules import current_set
from . import report_inputs, report_invoices, revenue, signed_billing
from .models import InvoiceIssue
from .report_calculations import money, period_after, period_start
from .report_models import ReportInput, ReportPreparation

PAGE = 25


def project_scope(actor, case):
    """Only the organisation home can receive records from a different project."""
    if not finance_lead_membership(actor, case):
        return Case.objects.none()
    projects = role_cases(actor, ['case.read','finance.read']).filter(
        tenant=case.tenant, synthetic=case.synthetic, kind='project')
    organisation = current_set(case.tenant, case.synthetic)
    if not organisation or organisation.home_id != case.pk:
        return projects.filter(pk=case.pk)
    return projects


def issues(actor, case, period):
    first = period_start(period)
    if not 2000 <= first.year <= 2099:
        raise ValidationError('Choose a reporting month.')
    end = datetime.combine(period_start(period_after(first, 1)), time.min, revenue.ZONE)
    return InvoiceIssue.objects.filter(
        report_invoices.number_scope(case), invoice__case__in=project_scope(actor, case), created_at__lt=end,
    ).select_related('invoice__case', 'invoice__preparation__coverage', 'number').order_by('-pk')


def batches(case, period):
    rows = ReportInput.objects.filter(case=case, period=period, source__in=('bills','settlements'))
    active = {r.source:r for r in rows.order_by('source','-version').distinct('source')}
    return active.get('bills'), active.get('settlements')


def prior(batch):
    return str(batch.pk if batch else 0)


class Selection:
    """Compare both printed numbers and work references with the exact current files."""
    def __init__(self, case, period, bills, payments):
        self.case, self.period = case, period
        self.rows = [r for r in bills.records if r['reference']!='none'] if bills else []
        self.linked = {r['invoice'].casefold() for r in self.rows if r['type'] in report_invoices.NATIVE}
        self.manual = {r['invoice'].casefold() for r in self.rows if r['type'] not in report_invoices.NATIVE}
        self.refs = {r['reference'].casefold() for r in self.rows}
        if payments:
            self.manual.update(r['invoice'].casefold() for r in payments.records if r['reference']!='none')
        self.can_confirm = not self.manual and (not payments or bool(payments.records[0].get('registered_for')))
        self.confirmed = bool(payments and bills and payments.records[0].get('registered_for') == bills.pk)

    def detail(self, issue):
        invoice = issue.invoice
        customer = invoice.preparation.coverage.customer
        printed = getattr(issue,'number',None)
        number = printed.number if printed else invoice.reference
        aliases = {number.casefold(), invoice.reference.casefold()}
        due = signed_billing.due(invoice,issue)
        state = 'ready'
        if number.casefold() in self.linked or (invoice.case_id == self.case.pk and self.linked.intersection(aliases)):
            state = 'linked'
        elif aliases.intersection(self.manual) or ('issued '+number).casefold() in self.refs:
            state = 'overlap'
        elif (not due or not customer or invoice.currency!='NGN' or invoice.amount_basis!='gross_including_tax'
              or Decimal(money(invoice.amount))!=invoice.amount):
            state = 'review'
        row = dict(id=issue.pk,number=number,numbered=bool(printed),customer=customer, project=invoice.case.title, currency=invoice.currency,
                   date=issue.created_at.astimezone(revenue.ZONE).date().isoformat(), amount=money(invoice.amount),
                   due=due.isoformat() if due else None, state=state)
        row['pin'] = digest(['report-invoice/1',str(self.case.pk),self.period,issue.pk,str(invoice.case_id),row])
        return row


def page(actor, case_id, period, before=None):
    case = get_object_or_404(revenue.finance_cases(actor,True), pk=case_id)
    qs = issues(actor, case, period)
    if before is not None:
        if not before.isascii() or not before.isdigit() or not 0 < len(before) <= 19 or not 0 < int(before) < 2**63:
            raise ValidationError('Check the invoice page.')
        qs = qs.filter(pk__lt=int(before))
    items = list(qs[:PAGE+1])
    bills, payments = batches(case,period)
    selected = Selection(case,period,bills,payments)
    return dict(items=[selected.detail(i) for i in items[:PAGE]],
                before=items[PAGE-1].pk if len(items)>PAGE else None, prior=prior(bills), payments=prior(payments),
                linked=len(selected.linked), can_confirm=selected.can_confirm, confirmed=selected.confirmed)


def _save(actor, case, period, source, previous, records):
    raw = json.dumps(dict(format='psl.register-selection/v1',source=source,period=period,records=records),
                     separators=(',',':'), sort_keys=True).encode()
    return report_inputs.save_batch(actor, case, period, source, previous, raw, records)


@transaction.atomic
def attach(actor, case_id, period, body):
    case = get_object_or_404(revenue.finance_cases(actor, True).select_for_update(), pk=case_id)
    bills, payments = batches(case,period)
    if prior(bills)!=body['prior'] or prior(payments)!=body['payments']:
        raise ValidationError('STALE_VERSION: The invoice or payment file changed. Check the current records.')
    selected = Selection(case,period,bills,payments)
    requested = {r['id']:r['pin'] for r in body['items']}
    if (not body['checked'] or len(requested)!=len(body['items']) or len(requested)>PAGE or
            (not requested and not (selected.linked and body['all_recorded'] and not selected.confirmed))):
        raise ValidationError('Select each issued invoice once and confirm the records you checked.')
    if body['all_recorded'] and not selected.can_confirm:
        raise ValidationError('Keep the separate payments file for the other invoices and adjustments.')
    found = list(issues(actor, case, period).filter(pk__in=requested))
    if len(found)!=len(requested):
        raise ValidationError('STALE_VERSION: Check which invoices are available for this period.')
    ids = []
    for issue in found:
        detail = selected.detail(issue)
        number = detail['number']
        if detail['pin']!=requested[issue.pk] or detail['state']!='ready':
            raise ValidationError('STALE_VERSION: Review any overlapping or changed invoices before adding them.')
        selected.rows.append(dict(reference='Issued '+number, type='registered', date=detail['date'],
            invoice=number, customer=detail['customer'], project_id=str(issue.invoice.case_id),
            issue_id=issue.pk, due='', amount='', tax=''))
        selected.linked.add(number.casefold())
        ids.append(issue.pk)
    projects = {r['project_id'] for r in selected.rows if r['type']=='registered'}
    report_invoices.check_access(actor,case,True,projects)
    if ids:
        # Whole-month 'none' markers cannot remain on a month with a linked bill.
        months = {r['date'][:7] for r in selected.rows}
        markers = [r for r in bills.records if r['reference']=='none' and r['date'][:7] not in months] if bills else []
        bills = _save(actor, case, period, 'bills', bills, selected.rows + markers)
    if body['all_recorded']:
        # The operator vouches for coverage. This is never inferred from an empty
        # file or from the lack of invoice objects in the accounting connection.
        marker = dict(reference='none', date=report_inputs.closing_date(period_start(period)), registered_for=bills.pk)
        payments = _save(actor,case,period,'settlements',payments,[marker])
    # Continue the same subscription with the person who selected the protected
    # sources. Never borrow that person's access for a different preparer.
    if projects:
        waiting = ReportPreparation.objects.select_for_update().filter(
            case=case, period=period, kind='receivables', state='queued').first()
        if waiting and waiting.actor_id != actor.pk:
            event(actor,case,'finance.preparation_reassigned',request=waiting.pk,previous=waiting.actor_id)
            waiting.actor = actor
            waiting.save(update_fields=['actor'])
    event(actor,case,'finance.register_linked',period=period,issues=ids,bills=bills.pk,
          settlements=payments.pk if payments else None,only_recorded=body['all_recorded'])
    return dict(version=bills.version,added=len(ids),confirmed=body['all_recorded'])
