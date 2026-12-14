"""Resolve only explicitly selected factory invoices and applied cash as at the Lagos cutoff."""
from datetime import datetime, time
from decimal import Decimal

from django.db.models import Q
from apps.identity.services import require
from .models import InvoiceIssue, InvoiceCorrectionAcceptance, CashAllocation
from .report_calculations import period_after, period_start, money
from .revenue import ZONE
from . import signed_billing


def native_selection(batch):
    return [r for r in batch.records if r.get('type')=='factory'] if batch else []


def check_access(actor,case,selected):
    if selected:
        require(actor,case,'finance.read')


def compiled(case,period,selected,*,manual_numbers=()):
    end = datetime.combine(period_start(period_after(period_start(period),1)),time.min,ZONE)
    names = {r['invoice'] for r in selected}
    issues = list(InvoiceIssue.objects.filter(
        Q(invoice__reference__in=names) |
        Q(number__number__in=names,number__tenant=case.tenant,number__synthetic=case.synthetic),
        invoice__case=case,created_at__lt=end,
    ).select_related('invoice__preparation__coverage','number').order_by('pk'))
    ids = [i.pk for i in issues]
    by_number = {}
    for i in issues:
        # Older bills have only a work reference. New bills also have a printed
        # invoice number. Both identify one obligation, even across two rows.
        aliases = {i.invoice.reference}
        number = getattr(i,'number',None)
        if number and (number.tenant,number.synthetic)==(case.tenant,case.synthetic):
            aliases.add(number.number)
        for ref in aliases:
            by_number[ref] = None if ref in by_number else i
    events = []
    problems = []
    if set(manual_numbers).intersection(names.union(by_number)):
        problems.append('Remove manual entries for Factory invoices. Applied payments and corrections are already included.')
    included = {}
    bills = []
    for r in selected:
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
        bills.append(dict(r,amount=money(inv.amount),due=due.isoformat(),tax='0'))

    def amount_event(issue_id,when,ref,signed,kind):
        row = included.get(issue_id)
        if not row:
            return
        if Decimal(money(signed))!=signed:
            problems.append('Review sub-kobo precision for '+ref+'.')
            return
        events.append(dict(customer=row['customer'],invoice=row['invoice'],type=kind,
                           reference=ref,date=when.astimezone(ZONE).date().isoformat(),amount=money(abs(signed))))

    for item in InvoiceCorrectionAcceptance.objects.filter(correction__case=case,correction__issue_id__in=ids,
            created_at__lt=end).select_related('correction').order_by('pk'):
        delta = Decimal(item.payload['signed_delta'])
        amount_event(item.correction.issue_id,item.created_at,f'Auto correction {item.pk}',delta,
                     'debit' if delta>0 else 'credit')
    for item in CashAllocation.objects.filter(issue_id__in=ids,lot__receipt__case=case,created_at__lt=end).exclude(
            Q(cashreversal__created_at__lt=end)|Q(lot__cashreversal__created_at__lt=end)).order_by('pk'):
        amount_event(item.issue_id,item.created_at,f'Auto allocation {item.pk}',item.amount,'receipt')
    return bills,events,problems
