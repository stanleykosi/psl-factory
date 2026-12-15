"""Resolve only explicitly selected factory invoices and applied cash as at the Lagos cutoff."""
from datetime import datetime, time
from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db.models import F, Q
from apps.identity.services import require
from .models import InvoiceIssue, InvoiceCorrectionAcceptance, CashAllocation
from .report_calculations import period_after, period_start, money
from .revenue import ZONE
from . import signed_billing


NATIVE = ('factory', 'registered')


def native_selection(batch):
    return [r for r in batch.records if r.get('type') in NATIVE] if batch else []


def number_scope(case):
    # Legacy invoices keep their original work reference. Never issue a new
    # customer number just to produce an internal report.
    return Q(number__isnull=True) | Q(number__tenant=case.tenant, number__synthetic=case.synthetic)


def project_ids(batch):
    return {row['project_id'] for row in native_selection(batch) if row['type'] == 'registered'}


def check_access(actor, case, selected, projects=()):
    if selected:
        require(actor, case, 'finance.read')
    if projects:
        # An export, forecast or Chidi answer must still respect the source projects.
        from .report_register import project_scope
        if project_scope(actor, case).filter(pk__in=projects).count() != len(set(projects)):
            raise PermissionDenied


def compiled(case,period,selected,*,manual_numbers=()):
    end = datetime.combine(period_start(period_after(period_start(period),1)),time.min,ZONE)
    names = {r['invoice'] for r in selected if r['type']=='factory'}
    registered = {r['issue_id'] for r in selected if r['type']=='registered'}
    local = Q(invoice__case=case) & (
        Q(invoice__reference__in=names) |
        Q(number__number__in=names, number__tenant=case.tenant, number__synthetic=case.synthetic))
    # Only a server-generated selection can carry an immutable project issue ID.
    linked = Q(pk__in=registered, invoice__case__tenant=case.tenant,
               invoice__case__synthetic=case.synthetic, invoice__case__kind='project') & number_scope(case)
    issues = list(InvoiceIssue.objects.filter(local | linked, created_at__lt=end)
                  .select_related('invoice__preparation__coverage','number').order_by('pk'))
    by_id = {i.pk:i for i in issues}
    ids = list(by_id)
    by_number = {}
    aliases_used = set()
    for i in issues:
        # Older bills have only a work reference. New bills also have a printed
        # invoice number. Both identify one obligation, even across two rows.
        aliases = {i.invoice.reference}
        number = getattr(i,'number',None)
        if number and (number.tenant,number.synthetic)==(case.tenant,case.synthetic):
            aliases.add(number.number)
        aliases_used.update(ref.casefold() for ref in aliases)
        if i.invoice.case_id == case.pk:
            for ref in aliases:
                by_number[ref] = None if ref in by_number else i
    events = []
    problems = []
    if {ref.casefold() for ref in manual_numbers}.intersection(aliases_used | {n.casefold() for n in names}):
        problems.append('Remove manual entries for Factory invoices. Applied payments and corrections are already included.')
    included = {}
    bills = []
    for r in selected:
        if r['type']=='registered':
            issued = by_id.get(r['issue_id'])
            if issued and str(issued.invoice.case_id) != r['project_id']:
                issued = None
            if issued:
                printed = getattr(issued,'number',None)
                if r['invoice'] != (printed.number if printed else issued.invoice.reference):
                    issued = None
        else:
            issued = by_number.get(r['invoice'])
        if not issued:
            problems.append('Verify a single issued invoice before the cutoff for '+r['reference']+'.')
            continue
        if issued.pk in included:
            problems.append('List each Factory invoice only once. Check the invoice number and work reference for '+r['reference']+'.')
            continue
        inv = issued.invoice
        due = signed_billing.due(inv,issued) if inv.preparation.kind==signed_billing.KIND else inv.due_date
        if (inv.currency!='NGN' or inv.amount_basis!='gross_including_tax' or due is None or
                inv.preparation.coverage.customer!=r['customer'] or Decimal(money(inv.amount))!=inv.amount or
                issued.created_at.astimezone(ZONE).date().isoformat()!=r['date']):
            problems.append('Check the issue date, customer, due date and gross naira basis for '+r['reference']+'.')
            continue
        included[issued.pk] = r
        bill = dict(r, amount=money(inv.amount), due=due.isoformat(), tax='0')
        if r['type']=='registered':
            from .invoice_sends import amounts
            bill['breakdown'] = amounts(inv)
            bill['work_reference'] = inv.reference
        bills.append(bill)

    def amount_event(issue_id,when,ref,signed,kind):
        row = included.get(issue_id)
        if not row:
            return
        if Decimal(money(signed))!=signed:
            problems.append('Review sub-kobo precision for '+ref+'.')
            return
        events.append(dict(customer=row['customer'],invoice=row['invoice'],type=kind,
                           reference=ref,date=when.astimezone(ZONE).date().isoformat(),amount=money(abs(signed))))

    for item in InvoiceCorrectionAcceptance.objects.filter(correction__case=F('correction__issue__invoice__case'),correction__issue_id__in=ids,
            created_at__lt=end).select_related('correction').order_by('pk'):
        delta = Decimal(item.payload['signed_delta'])
        amount_event(item.correction.issue_id,item.created_at,f'Auto correction {item.pk}',delta,
                     'debit' if delta>0 else 'credit')
    for item in CashAllocation.objects.filter(issue_id__in=ids,lot__receipt__case=F('issue__invoice__case'),created_at__lt=end).exclude(
            Q(cashreversal__created_at__lt=end)|Q(lot__cashreversal__created_at__lt=end)).order_by('pk'):
        amount_event(item.issue_id,item.created_at,f'Auto allocation {item.pk}',item.amount,'receipt')
    return bills,events,problems


def source_rows(source, batch, columns, resolved):
    """Keep the selection digest, but show what the register actually contributed."""
    if source=='settlements' and batch.records[0].get('registered_for'):
        # The marker means "no other file". It says nothing about money paid.
        return columns, resolved or [dict(date=batch.records[0]['date'],
            reference='No applied payments or accepted corrections in the selected records')]
    if source!='bills' or not project_ids(batch):
        return columns, batch.records
    issued = {r['issue_id']:r for r in resolved if r['type']=='registered'}
    rows = []
    for row in batch.records:
        item = issued.get(row.get('issue_id'))
        if item is None:
            rows.append(row)
            continue
        detail = item['breakdown']
        rows.append(dict(row, due=item['due'], amount=detail['net'], tax=detail['tax'],
                         issued_gross=item['amount'], work_reference=item['work_reference']))
    return columns + ['issued_gross','work_reference'], rows
