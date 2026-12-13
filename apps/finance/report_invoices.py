"""Resolve only explicitly selected factory invoices and applied cash as at the Lagos cutoff."""
from datetime import datetime, time
from decimal import Decimal

from django.db.models import Q
from apps.identity.services import require
from .models import InvoiceIssue, InvoiceCorrectionAcceptance, CashAllocation
from .report_calculations import period_after, period_start, money
from .revenue import ZONE


def native_selection(batch):
    return [r for r in batch.records if r.get('type')=='factory'] if batch else []


def check_access(actor,case,selected):
    if selected:
        require(actor,case,'finance.read')


def compiled(case,period,selected):
    end = datetime.combine(period_start(period_after(period_start(period),1)),time.min,ZONE)
    names = {r['invoice'] for r in selected}
    issues = list(InvoiceIssue.objects.filter(invoice__case=case,invoice__reference__in=names,
        created_at__lt=end).select_related('invoice__preparation__coverage').order_by('pk'))
    ids = [i.pk for i in issues]
    by_number = {}
    for i in issues:
        ref = i.invoice.reference
        by_number[ref] = None if ref in by_number else i
    events = []
    problems = []
    included = {}
    bills = []
    for r in selected:
        issued = by_number.get(r['invoice'])
        if not issued:
            problems.append('Verify a single issued invoice before the cutoff for '+r['reference']+'.')
            continue
        inv = issued.invoice
        if (inv.currency!='NGN' or inv.amount_basis!='gross_including_tax' or inv.due_date is None or
                inv.preparation.coverage.customer!=r['customer'] or Decimal(money(inv.amount))!=inv.amount or
                issued.created_at.astimezone(ZONE).date().isoformat()!=r['date']):
            problems.append('Check the issue date, customer, due date and gross naira basis for '+r['reference']+'.')
            continue
        included[issued.pk] = r
        bills.append(dict(r,amount=money(inv.amount),due=inv.due_date.isoformat(),tax='0'))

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
